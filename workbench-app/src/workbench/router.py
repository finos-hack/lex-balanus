"""The model router: per-task model selection over configurable connections.

PRD spec/40 §6. Enforces: resolution order (program override → user toggle →
default), model-diversity constraints against actually-used models (G5),
fail-closed privacy for sensitive tasks (ADR-016), schema-validated
structured outputs, provenance stamps on every call (G4), and a per-program
cost meter with hard stop.

Where a call goes is a connection (providers.py): OpenRouter by default, or an
organization's own endpoint (Azure OpenAI, Claude in Microsoft Foundry, Amazon
Bedrock, a self-hosted server). The checks above apply identically to all.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import resources
from typing import Any, Callable, Optional

import httpx
import jsonschema

from .config import Registry, TaskConfig
from .model_errors import (  # noqa: F401 — re-exported; callers import these from router
    BudgetExceededError,
    DiversityViolationError,
    MissingAPIKeyError,
    RouterError,
    RoutingError,
    SensitiveTaskPolicyError,
    StructuredOutputError,
    UpstreamError,
)
from .providers import Connection, Route, build_connections

OPENROUTER_BASE = "https://openrouter.ai/api/v1"


def _sha(data: Any) -> str:
    if not isinstance(data, (bytes, bytearray)):
        data = json.dumps(data, sort_keys=True, default=str).encode()
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _extract_json(text: str) -> Any:
    """Parse a JSON object from model output, tolerating markdown fences and
    surrounding prose."""
    t = text.strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        start, end = t.find("{"), t.rfind("}")
        if start >= 0 and end > start:
            return json.loads(t[start:end + 1])
        raise ValueError("no JSON object found in model output")


def _stamp_schema() -> dict:
    with resources.files("workbench.contracts").joinpath("provenance_stamp.schema.json").open() as f:
        return json.load(f)


@dataclass(frozen=True)
class CallContext:
    """Everything program-specific about one model call. Passed per call (never by
    switching shared router attributes) so concurrent calls for different programs
    cannot pick up each other's models, independence rule or run history."""
    program_id: Optional[str]
    program_overrides: dict
    independence: str
    independence_basis: Optional[str]


_CALL: ContextVar[Optional[CallContext]] = ContextVar("lex_balanus_call", default=None)


@dataclass
class Resolution:
    model: str
    source: str  # program_override | user_override | default


@dataclass
class ModelRouter:
    registry: Registry
    api_key: Optional[str] = None
    program_overrides: dict[str, str] = field(default_factory=dict)
    user_overrides: dict[str, str] = field(default_factory=dict)
    budget_usd: Optional[float] = None
    transport: Optional[httpx.BaseTransport] = None  # injectable for tests
    sleep: Callable[[float], None] = time.sleep
    max_attempts: int = 3
    # Independence rule for tasks that must not share a maker with the task they
    # check. Call-scoped like program_overrides: the server sets it from the
    # program's LOCKED model policy (policy.effective_independence). Only
    # "different_model" relaxes it, and every affected stamp records the basis.
    independence: str = "different_maker"
    independence_basis: Optional[str] = None
    token_provider: Optional[Callable[[str], str]] = None        # Azure managed identity (tests inject)
    bedrock_client_factory: Optional[Callable[..., Any]] = None  # boto3 bedrock-runtime (tests inject)

    run_records: list[dict] = field(default_factory=list)
    spent_usd: float = 0.0
    # (program_id, task_id, model_served) per call: diversity checks look only at
    # runs of the SAME program.
    _history: list = field(default_factory=list, repr=False)
    _lock: Any = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        if self.api_key is None:
            self.api_key = os.environ.get("OPENROUTER_API_KEY")
        self._stamp_schema = _stamp_schema()
        self.connections, self.default_connection = build_connections(
            self.registry.settings, transport=self.transport, sleep=self.sleep,
            max_attempts=self.max_attempts, token_provider=self.token_provider,
            bedrock_client_factory=self.bedrock_client_factory)

    # ---------------- routing ----------------

    def route(self, model_id: str) -> Route:
        """Where MODEL_ID runs. Raises RoutingError (before any network) if nowhere."""
        dep = self.registry.settings.deployments.get(model_id)
        name = (dep.connection if dep and dep.connection else None) or self.default_connection
        if name is None:
            raise RoutingError(f"model '{model_id}' has no deployment and settings.default_connection is not set")
        conn = self.connections[name]
        if dep is None and conn.type != "openrouter":
            raise RoutingError(
                f"model '{model_id}' has no entry under settings.deployments for connection '{name}' "
                f"({conn.type}); add one mapping it to your deployment or model ID")
        return Route(model_id, conn, dep, dep.model if dep else model_id)

    def routable(self, model_id: str) -> Optional[dict]:
        """For the UI: where a model would run, or None if it cannot."""
        try:
            r = self.route(model_id)
        except RoutingError:
            return None
        return {"connection": r.connection.name, "type": r.connection.type, "model": r.provider_model}

    # ---------------- resolution & constraints ----------------

    @staticmethod
    def family(model_id: str) -> str:
        """Interim family notion: provider prefix (ADR-017f notes its limits)."""
        return model_id.split("/")[0]

    def _family(self, model_id: str) -> str:
        """Family for the diversity rule: a deployment's declared maker if set
        (so a renamed Azure/Bedrock deployment keeps its true family), else the prefix."""
        dep = self.registry.settings.deployments.get(model_id)
        return dep.family if dep and dep.family else self.family(model_id)

    def _ctx(self) -> CallContext:
        """The current call's context; outside a call, the router's own defaults."""
        return _CALL.get() or CallContext(None, self.program_overrides, self.independence,
                                          self.independence_basis)

    def resolve(self, task_id: str, program_overrides: Optional[dict] = None) -> Resolution:
        self.registry.task(task_id)  # existence check
        po = program_overrides if program_overrides is not None else self._ctx().program_overrides
        if task_id in po:
            return Resolution(po[task_id], "program_override")
        if task_id in self.user_overrides:
            return Resolution(self.user_overrides[task_id], "user_override")
        return Resolution(self.registry.task(task_id).default_model, "default")

    def used_model_for(self, task_id: str) -> Optional[str]:
        pid = self._ctx().program_id
        for rec_pid, rec_task, served in reversed(self._history):
            if rec_pid == pid and rec_task == task_id:
                return served
        return None

    def _forbidden_families(self, task: TaskConfig) -> set[str]:
        out: set[str] = set()
        for other_id in task.must_differ_family_from:
            used = self.used_model_for(other_id)
            # Compare against the run actually performed; fall back to that
            # task's resolved model only if it has not run yet.
            target = used or self.resolve(other_id).model
            out.add(self._family(target))
        return out

    def _identity(self, model_id: str) -> tuple[str, str]:
        """What actually runs: two model IDs routed to the same deployment are the same model."""
        try:
            r = self.route(model_id)
            return (r.connection.name, r.provider_model)
        except RoutingError:
            return ("", model_id)

    def _checked_against(self, task: TaskConfig) -> dict[str, str]:
        return {o: (self.used_model_for(o) or self.resolve(o).model) for o in task.must_differ_family_from}

    def _check_diversity(self, task_id: str, task: TaskConfig, model: str) -> list[str]:
        if task.must_differ_family_from and self._ctx().independence == "different_model":
            # Same-maker opt-in (a locked program policy permitted by the install):
            # the check must still run on a DIFFERENT model than the work it checks.
            taken = {self._identity(m) for m in self._checked_against(task).values()}
            if self._identity(model) in taken:
                raise DiversityViolationError(
                    f"Task '{task_id}' must use a different model from {task.must_differ_family_from} "
                    f"(this program allows the same maker, not the same model); '{model}' is the same model"
                )
            return [m for m in task.fallbacks if self._identity(m) not in taken]
        forbidden = self._forbidden_families(task)
        if self._family(model) in forbidden:
            raise DiversityViolationError(
                f"Task '{task_id}' must differ in family from {task.must_differ_family_from}; "
                f"'{model}' matches a forbidden family {sorted(forbidden)}"
            )
        return [m for m in task.fallbacks if self._family(m) not in forbidden]

    # ---------------- the single integration ----------------

    def call(self, task_id: str, messages: list[dict], *, input_ref: Any = None,
             program_id: Optional[str] = None, program_overrides: Optional[dict] = None,
             independence: Optional[str] = None, independence_basis: Optional[str] = None) -> tuple[Any, dict]:
        """One model call. Program-specific settings travel with the call; omitted
        ones fall back to the router's own (single-user and test use)."""
        ctx = CallContext(
            program_id=program_id,
            program_overrides=program_overrides if program_overrides is not None else self.program_overrides,
            independence=independence or self.independence,
            independence_basis=independence_basis if independence_basis is not None else self.independence_basis)
        token = _CALL.set(ctx)
        try:
            return self._call(task_id, messages, input_ref=input_ref)
        finally:
            _CALL.reset(token)

    def _call(self, task_id: str, messages: list[dict], *, input_ref: Any = None) -> tuple[Any, dict]:
        ctx = self._ctx()
        task = self.registry.task(task_id)
        settings = self.registry.settings
        res = self.resolve(task_id)
        primary = self.route(res.model)  # RoutingError: no network

        # Fail closed BEFORE any network activity (ADR-016).
        if task.sensitive and not primary.connection.privacy_eligible(settings):
            raise SensitiveTaskPolicyError(primary.connection.privacy_refusal(task_id, settings))
        self._check_credentials(primary)
        if self.budget_usd is not None and self.spent_usd >= self.budget_usd:
            raise BudgetExceededError(
                f"Program budget ${self.budget_usd:.2f} exhausted (${self.spent_usd:.4f} spent); "
                "hard stop — Program Owner acknowledgment required to lift"
            )
        if self.budget_usd is not None and self._price(primary) is None and primary.connection.type != "openrouter":
            raise RoutingError(
                f"no price for '{primary.provider_model}' under settings.prices — a program budget "
                "cannot be enforced without one")

        fallbacks = self._check_diversity(task_id, task, res.model)
        candidates = [primary] + self._fallback_routes(fallbacks, primary, task.sensitive)

        payload: dict[str, Any] = {"model": res.model, "messages": messages, **task.params}
        if primary.connection.type == "openrouter":
            payload["provider"] = {"data_collection": settings.data_collection}
            payload["usage"] = {"include": True}
            if len(candidates) > 1:
                payload["models"] = [c.model for c in candidates]
            if task.sensitive:
                payload["provider"]["zdr"] = True

        schema = None
        if task.structured_output:
            # Provider-side strict schemas reject anything richer than their
            # dialect (observed live: Azure requires additionalProperties:false
            # throughout). So: embed the schema in the prompt, validate
            # LOCALLY, and repair once — per PRD §6.2. No response_format.
            schema = json.loads(self.registry.resolve_schema_path(task.structured_output).read_text())
            fmt = ("\n\n===== OUTPUT FORMAT (mandatory) =====\n"
                   "Respond with ONLY a single JSON object — no markdown fences, no "
                   "commentary — that validates against this JSON Schema:\n"
                   + json.dumps(schema))
            messages = list(messages)
            if messages and messages[-1].get("role") == "user":
                messages[-1] = {**messages[-1], "content": messages[-1]["content"] + fmt}
            else:
                messages.append({"role": "user", "content": fmt})
            payload["messages"] = messages

        data, used, tried = self._send(candidates, payload, task.sensitive)
        content = data["choices"][0]["message"]["content"]
        finish = data["choices"][0].get("finish_reason") or ""
        usages = [data.get("usage") or {}]
        dropped = set(data.get("_dropped") or [])
        repair_attempts = 0

        output: Any = content
        if schema is not None:
            while True:
                try:
                    output = _extract_json(content)
                    jsonschema.validate(output, schema)
                    break
                except (json.JSONDecodeError, jsonschema.ValidationError, ValueError) as e:
                    if repair_attempts >= 1:
                        # The failed calls still burned real tokens — count them
                        # against the budget even though no artifact results.
                        with self._lock:
                            self.spent_usd += sum(float(u.get("cost", 0.0)) for u in usages)
                        import jsonschema as _js
                        if isinstance(e, _js.ValidationError):
                            detail = (f"[{e.validator}] at $.{'.'.join(str(x) for x in e.absolute_path)}: "
                                      f"{e.message[:400]}")
                        else:
                            detail = f"[{type(e).__name__}] {str(e)[:400]}"
                        if finish == "length":
                            detail += (f" — the model's output was truncated at the token limit; "
                                       f"raise max_tokens for task '{task_id}'")
                        raise StructuredOutputError(
                            f"Task '{task_id}': model output failed schema validation after a repair "
                            f"attempt and may not enter an artifact: {detail}"
                        ) from e
                    repair_attempts += 1
                    repair = dict(payload)
                    if finish == "length":
                        # Output was cut off at the token limit — re-run the ORIGINAL
                        # request with more room, rather than asking the model to
                        # "fix" a truncated JSON blob (which just truncates again).
                        repair["max_tokens"] = min(int(payload.get("max_tokens") or 4096) * 2, 64000)
                    else:
                        repair["messages"] = messages + [
                            {"role": "assistant", "content": content},
                            {"role": "user", "content": "That output failed JSON Schema validation:\n"
                             + str(e)[:1500] + "\nReturn ONLY the corrected JSON object — no fences, no commentary."},
                        ]
                    # Repair on the route that produced the output, not the primary.
                    data2 = (self._post(repair, used) if used.connection.type == "openrouter"
                             else self._send_one(used, repair, task.sensitive))
                    content = data2["choices"][0]["message"]["content"]
                    finish = data2["choices"][0].get("finish_reason") or ""
                    usages.append(data2.get("usage") or {})
                    dropped |= set(data2.get("_dropped") or [])

        usage = {
            "prompt_tokens": sum(int(u.get("prompt_tokens", 0)) for u in usages),
            "completion_tokens": sum(int(u.get("completion_tokens", 0)) for u in usages),
            "cost": sum(float(u.get("cost", 0.0)) for u in usages),
        }
        if used.connection.type == "openrouter":
            model_served = data.get("model", res.model)
            provider = data.get("provider", "openrouter")
            fallback_history = [] if model_served == res.model else [res.model]
            cost_basis = "provider_reported"
        else:
            model_served = used.model
            provider = used.connection.type
            fallback_history = tried
            cost_basis = "price_table" if self._price(used) is not None else "unpriced"
        stamp = {
            "task_id": task_id,
            "model_requested": res.model,
            "model_served": model_served,
            "provider": provider,
            "params": task.params,
            "request_id": data.get("id"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "app_commit": os.environ.get("WORKBENCH_COMMIT") or os.environ.get("RENDER_GIT_COMMIT") or "dev",
            "registry_version": self.registry.registry_version,
            "prompt_hash": _sha(messages),
            "skill_version": task.skill_version,
            "fallback_history": fallback_history,
            "input_hash": _sha(input_ref if input_ref is not None else messages),
            "output_hash": _sha(content),
            "resolution_source": res.source,
            "repair_attempts": repair_attempts,
            **used.connection.describe(),
            "deployment": used.provider_model,
            "cost_basis": cost_basis,
            "cost": {
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "usd": float(usage.get("cost", 0.0)),
            },
        }
        if dropped:
            stamp["params_dropped"] = sorted(dropped)
        if task.sensitive:
            stamp["privacy"] = used.connection.privacy_record()
        if task.must_differ_family_from:
            stamp["independence"] = {"rule": ctx.independence,
                                     "checked_against": self._checked_against(task)}
            if ctx.independence == "different_model":
                stamp["independence"]["basis"] = ctx.independence_basis or ""
        jsonschema.validate(stamp, self._stamp_schema)  # dogfood ADR-015 at every call
        with self._lock:
            self.run_records.append(stamp)
            self._history.append((ctx.program_id, task_id, stamp["model_served"]))
            self.spent_usd += stamp["cost"]["usd"]
        return output, stamp

    # ---------------- dispatch ----------------

    def _check_credentials(self, route: Route) -> None:
        if route.connection.type == "openrouter":
            if not self.api_key:
                raise MissingAPIKeyError("OPENROUTER_API_KEY not set")
        else:
            route.connection.check_credentials()

    def _fallback_routes(self, fallbacks: list[str], primary: Route, sensitive: bool) -> list[Route]:
        """Fallbacks that can actually serve: routable, credentialed and, for a
        sensitive task, privacy-eligible. An OpenRouter primary keeps OpenRouter's
        own server-side fallback list, so only OpenRouter routes join it."""
        out: list[Route] = []
        for m in fallbacks:
            try:
                r = self.route(m)
                self._check_credentials(r)
            except (RoutingError, MissingAPIKeyError):
                continue
            if sensitive and not r.connection.privacy_eligible(self.registry.settings):
                continue
            if primary.connection.type == "openrouter" and r.connection.type != "openrouter":
                continue
            out.append(r)
        return out

    def _send(self, candidates: list[Route], payload: dict, sensitive: bool) -> tuple[dict, Route, list[str]]:
        primary = candidates[0]
        if primary.connection.type == "openrouter":
            data = self._post(payload, primary)  # OpenRouter falls back server-side via payload["models"]
            served = data.get("model", primary.model)
            used = next((c for c in candidates if c.model == served), primary)
            return data, used, []
        tried: list[str] = []
        last: Exception | None = None
        for r in candidates:
            try:
                return self._send_one(r, payload, sensitive), r, tried
            except UpstreamError as e:
                tried.append(r.model)
                last = e
        raise UpstreamError(f"all routes failed for '{primary.model}' (tried {tried}): {last}")

    def _send_one(self, r: Route, payload: dict, sensitive: bool) -> dict:
        if r.connection.type == "openrouter":
            p = {k: v for k, v in payload.items() if k != "models"}
            p["model"] = r.model
            p["provider"] = {"data_collection": self.registry.settings.data_collection,
                             **({"zdr": True} if sensitive else {})}
            p["usage"] = {"include": True}
            return self._post(p, r)
        data = r.connection.complete(payload, r)
        price = self._price(r)
        u = data["usage"]
        u["cost"] = (u["prompt_tokens"] * price.input + u["completion_tokens"] * price.output) / 1e6 if price else 0.0
        return data

    def _price(self, r: Route):
        prices = self.registry.settings.prices
        return prices.get(r.provider_model) or prices.get(r.model)

    def _post(self, payload: dict, route: Optional[Route] = None) -> dict:
        base = route.connection.base() if route is not None else self.registry.settings.base_url
        url = f"{base}/chat/completions"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        last: Exception | None = None
        # Large distillation calls (e.g. the cross-corpus defect pass: ~70k input
        # tokens plus a big structured-output generation) can run well past a
        # minute. A short read timeout there surfaces as a "stuck" request that
        # eventually fails, so allow a generous read window while keeping connect
        # fast to fail quickly on a genuinely unreachable endpoint.
        timeout = httpx.Timeout(300.0, connect=15.0)
        for attempt in range(self.max_attempts):
            try:
                with httpx.Client(transport=self.transport, timeout=timeout) as client:
                    r = client.post(url, json=payload, headers=headers)
                if r.status_code >= 500:
                    last = UpstreamError(f"HTTP {r.status_code}: {r.text[:200]}")
                elif r.status_code >= 400:
                    raise UpstreamError(f"HTTP {r.status_code}: {r.text[:500]}")
                else:
                    try:
                        data = r.json()
                    except ValueError:
                        # HTTP 200 with a malformed/truncated JSON body is a
                        # provider failure, not a value — retry like a 5xx.
                        last = UpstreamError(f"HTTP 200 with malformed JSON body: {r.text[:200]}")
                        self.sleep(2 ** attempt)
                        continue
                    content = (data.get("choices") or [{}])[0].get("message", {}).get("content")
                    if not content:
                        # Null/empty content (e.g., reasoning tokens exhausted the
                        # limit before any final text). A degenerate response is a
                        # failure, not a value — retry like a 5xx.
                        last = UpstreamError("provider returned empty/null message content")
                    else:
                        return data
            except (httpx.TransportError, httpx.TimeoutException) as e:
                last = e
            self.sleep(2**attempt)
        raise UpstreamError(f"OpenRouter call failed after {self.max_attempts} attempts: {last}")
