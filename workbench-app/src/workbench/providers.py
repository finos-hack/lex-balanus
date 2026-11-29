"""Model connections: where a model call actually goes.

The router decides WHICH model a task uses; a connection decides WHERE that
model is called and HOW. Connections are grouped by request format, not by
cloud, so a few of them cover most deployments:

  openrouter          OpenRouter (the default; unchanged behaviour).
  openai_compatible   Any OpenAI-style chat-completions endpoint: a self-hosted
                      server (vLLM, Ollama, ...), an internal gateway, or a
                      provider's OpenAI-compatible endpoint.
  azure_openai        Azure OpenAI / Microsoft Foundry deployments of OpenAI
                      models (commercial Azure or Azure Government).
  anthropic           Anthropic Messages API: Anthropic directly, Claude in
                      Microsoft Foundry, or Claude on Amazon Bedrock's
                      Messages endpoint.
  bedrock             Amazon Bedrock Converse API: any Bedrock model, commercial
                      AWS or AWS GovCloud, signed with IAM or a Bedrock API key.

Every connection takes the router's OpenAI-shaped request and returns an
OpenAI-shaped response, so the router's checks (privacy, diversity, schema
validation and repair, provenance, budget) work the same whichever is used.
Configuration lives under ``settings`` in models.yaml; see docs/DEPLOYMENT.md.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import quote, urlparse

import httpx

from .config import ConnectionConfig, Deployment, Settings
from .model_errors import MissingAPIKeyError, RoutingError, UpstreamError

TIMEOUT = httpx.Timeout(300.0, connect=15.0)
ANTHROPIC_VERSION = "2023-06-01"

# Parameters every format understands. Anything else in a task's params is an
# OpenRouter-ism; it is dropped for other connections and recorded in the stamp.
PORTABLE_PARAMS = {"max_tokens", "temperature", "top_p", "stop"}

DEFAULT_KEY_ENV = {
    "openrouter": "OPENROUTER_API_KEY",
    "openai_compatible": "MODEL_API_KEY",
    "azure_openai": "AZURE_OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "bedrock": "AWS_BEARER_TOKEN_BEDROCK",
}
DEFAULT_KEY_HEADER = {
    "openai_compatible": "Authorization",
    "azure_openai": "api-key",
    "anthropic": "x-api-key",
    "bedrock": "Authorization",
}


class _Retry(Exception):
    """A failure worth retrying: 5xx, throttling, malformed or empty body."""


def with_retries(send: Callable[[], dict], *, attempts: int, sleep: Callable[[float], None],
                 label: str) -> dict:
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return send()
        except _Retry as e:
            last = e
        except (httpx.TransportError, httpx.TimeoutException) as e:
            last = e
        sleep(2 ** attempt)
    raise UpstreamError(f"{label} call failed after {attempts} attempts: {last}")


def _json_or_retry(r: httpx.Response, label: str) -> dict:
    if r.status_code == 429 or r.status_code >= 500:
        raise _Retry(f"HTTP {r.status_code}: {r.text[:200]}")
    if r.status_code >= 400:
        raise UpstreamError(f"{label} HTTP {r.status_code}: {r.text[:500]}")
    try:
        return r.json()
    except ValueError:
        raise _Retry(f"HTTP {r.status_code} with malformed JSON body: {r.text[:200]}")


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, dict) and p.get("type") == "text":
                parts.append(p.get("text", ""))
            else:
                raise RoutingError("only text message content is supported on this connection")
        return "".join(parts)
    return "" if content is None else str(content)


def split_system(messages: list[dict]) -> tuple[Optional[str], list[dict]]:
    """System prompt out; user/assistant turns in, with consecutive same-role
    turns merged (Messages and Converse expect alternating roles)."""
    system: list[str] = []
    turns: list[dict] = []
    for m in messages:
        role, text = m.get("role"), _text(m.get("content"))
        if role == "system":
            system.append(text)
            continue
        if role not in ("user", "assistant"):
            role = "user"
        if turns and turns[-1]["role"] == role:
            turns[-1]["text"] += "\n\n" + text
        else:
            turns.append({"role": role, "text": text})
    return ("\n\n".join(system) or None), turns


def _openai_shape(*, content: str, finish: str, model: str, id_: Optional[str], provider: str,
                  prompt_tokens: int, completion_tokens: int, dropped: list[str]) -> dict:
    if not content:
        raise _Retry("provider returned empty/null message content")
    return {
        "id": id_, "model": model, "provider": provider,
        "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": finish}],
        "usage": {"prompt_tokens": int(prompt_tokens or 0), "completion_tokens": int(completion_tokens or 0)},
        "_dropped": dropped,
    }


@dataclass
class Route:
    """A model ID resolved to the connection and provider-side ID that serve it."""
    model: str                      # the ID tasks and the catalog use, e.g. anthropic/claude-sonnet-5
    connection: "Connection"
    deployment: Optional[Deployment]
    provider_model: str             # what the provider is asked for (deployment name, Bedrock ID, ...)


@dataclass
class Connection:
    name: str
    cfg: ConnectionConfig
    transport: Optional[httpx.BaseTransport] = None
    sleep: Callable[[float], None] = time.sleep
    max_attempts: int = 3
    token_provider: Optional[Callable[[str], str]] = None       # managed identity (injectable)
    bedrock_client_factory: Optional[Callable[..., Any]] = None  # IAM via boto3 (injectable)
    _token_cache: dict = field(default_factory=dict)

    @property
    def type(self) -> str:
        return self.cfg.type

    # ---------- policy & description ----------

    def secure_transport(self) -> bool:
        """TLS, or a loopback address, or an explicit allow_insecure_http."""
        if self.cfg.allow_insecure_http:
            return True
        if self.type == "bedrock" and self.cfg.auth.type == "iam" and not self.cfg.endpoint:
            return True  # boto3's default endpoints are HTTPS
        try:
            u = urlparse(self.base())
        except RoutingError:
            return True  # unroutable: refused elsewhere
        return u.scheme == "https" or (u.hostname or "") in ("localhost", "127.0.0.1", "::1")

    def privacy_problem(self, settings: Settings) -> Optional[str]:
        """Why this connection may not carry sensitive text, or None if it may."""
        if self.type == "openrouter":
            if not settings.zdr_pool_available:
                return "no ZDR/no-training-eligible provider pool available"
        elif not self.cfg.zdr_confirmed:
            return (f"connection '{self.name}' ({self.type}) is not confirmed as zero-data-retention "
                    "(set zdr_confirmed: true, with zdr_basis, only if your agreement provides it)")
        if not self.secure_transport():
            return (f"connection '{self.name}' uses plain http to a host other than this machine; "
                    "sensitive text needs TLS (or allow_insecure_http: true on a network you trust end to end)")
        return None

    def privacy_eligible(self, settings: Settings) -> bool:
        return self.privacy_problem(settings) is None

    def privacy_refusal(self, task_id: str, settings: Optional[Settings] = None) -> str:
        why = self.privacy_problem(settings) if settings is not None else None
        return f"Sensitive task '{task_id}': {why or 'connection not eligible'}; refusing to call"

    def privacy_record(self) -> dict:
        """What the stamp records about privacy on a sensitive call."""
        if self.type == "openrouter":
            return {"zdr": "requested_per_call", "data_collection": "deny"}
        out: dict = {"zdr": "attested_by_connection", "basis": self.cfg.zdr_basis or ""}
        if self.cfg.zdr_reviewed_on:
            out["reviewed_on"] = self.cfg.zdr_reviewed_on.isoformat()
        return out

    def base(self) -> str:
        c = self.cfg
        if self.type == "openrouter":
            return (c.base_url or "https://openrouter.ai/api/v1").rstrip("/")
        if self.type == "openai_compatible":
            if not c.base_url:
                raise RoutingError(f"connection '{self.name}': base_url is required")
            return c.base_url.rstrip("/")
        if self.type == "azure_openai":
            if c.base_url:
                return c.base_url.rstrip("/")
            if not c.endpoint:
                raise RoutingError(f"connection '{self.name}': endpoint is required (your Azure resource URL)")
            return c.endpoint.rstrip("/") + "/openai/v1"
        if self.type == "anthropic":
            return (c.base_url or "https://api.anthropic.com").rstrip("/")
        if self.type == "bedrock":
            if c.endpoint:
                return c.endpoint.rstrip("/")
            if not c.region:
                raise RoutingError(f"connection '{self.name}': region is required for bedrock")
            return f"https://bedrock-runtime.{c.region}.amazonaws.com"
        raise RoutingError(f"unknown connection type '{self.type}'")

    def describe(self) -> dict:
        """Stamp fields: where the call went. Host only: never a path, key or token."""
        try:
            host = urlparse(self.base()).hostname or ""
        except RoutingError:
            host = ""
        out = {"connection": self.name, "connection_type": self.type, "endpoint": host}
        if self.cfg.region:
            out["region"] = self.cfg.region
        return out

    # ---------- credentials ----------

    def _key_env(self) -> str:
        return self.cfg.auth.env or DEFAULT_KEY_ENV[self.type]

    def check_credentials(self) -> None:
        """Fail before any network activity if this connection cannot authenticate."""
        a = self.cfg.auth
        if a.type == "api_key" and not os.environ.get(self._key_env()):
            raise MissingAPIKeyError(f"{self._key_env()} not set (connection '{self.name}')")
        if a.type == "managed_identity" and self.token_provider is None:
            try:
                import azure.identity  # noqa: F401
            except ImportError:
                raise RoutingError(f"connection '{self.name}' uses managed_identity: install the azure "
                                   "extra (pip install -e '.[azure]')")
        if a.type == "managed_identity" and self.type == "anthropic" and not a.scope:
            raise RoutingError(f"connection '{self.name}': managed_identity needs auth.scope")
        if a.type == "iam":
            if self.type != "bedrock":
                raise RoutingError(f"connection '{self.name}': auth type iam is only for bedrock")
            if self.bedrock_client_factory is None:
                try:
                    import boto3  # noqa: F401
                except ImportError:
                    raise RoutingError(f"connection '{self.name}' uses IAM: install the aws extra "
                                       "(pip install -e '.[aws]')")

    def _token(self, scope: str) -> str:
        if self.token_provider is not None:
            return self.token_provider(scope)
        cached = self._token_cache.get(scope)
        if cached and cached[1] - 120 > time.time():
            return cached[0]
        from azure.identity import DefaultAzureCredential  # optional extra
        tok = DefaultAzureCredential().get_token(scope)
        self._token_cache[scope] = (tok.token, tok.expires_on)
        return tok.token

    def _azure_scope(self) -> str:
        if self.cfg.auth.scope:
            return self.cfg.auth.scope
        host = urlparse(self.base()).hostname or ""
        return ("https://cognitiveservices.azure.us/.default" if host.endswith(".azure.us")
                else "https://cognitiveservices.azure.com/.default")

    def _auth_headers(self) -> dict:
        a = self.cfg.auth
        if a.type == "none":
            return {}
        if a.type == "managed_identity":
            scope = self._azure_scope() if self.type == "azure_openai" else a.scope
            return {"Authorization": f"Bearer {self._token(scope)}"}
        key = os.environ.get(self._key_env())
        if not key:
            raise MissingAPIKeyError(f"{self._key_env()} not set (connection '{self.name}')")
        header = a.header or DEFAULT_KEY_HEADER.get(self.type, "Authorization")
        return {header: f"Bearer {key}" if header.lower() == "authorization" else key}

    # ---------- the call ----------

    def complete(self, payload: dict, route: Route) -> dict:
        """Send one OpenAI-shaped request; return an OpenAI-shaped response."""
        if self.type in ("openai_compatible", "azure_openai"):
            return self._chat_completions(payload, route)
        if self.type == "anthropic":
            return self._messages(payload, route)
        if self.type == "bedrock":
            return self._converse(payload, route)
        raise RoutingError(f"connection type '{self.type}' is dispatched by the router")

    def _portable(self, payload: dict, route: Route) -> tuple[dict, list[str]]:
        params, dropped = {}, []
        for k, v in payload.items():
            if k in ("model", "messages"):
                continue
            if k in PORTABLE_PARAMS:
                if k == "temperature" and route.deployment and not route.deployment.supports_temperature:
                    dropped.append(k)
                    continue
                params[k] = v
            else:
                dropped.append(k)
        return params, sorted(dropped)

    def _post_json(self, url: str, body: dict, headers: dict) -> tuple[dict, httpx.Headers]:
        def send() -> tuple[dict, httpx.Headers]:
            with httpx.Client(transport=self.transport, timeout=TIMEOUT) as client:
                r = client.post(url, json=body, headers=headers)
            return _json_or_retry(r, f"{self.name}:"), r.headers
        return send()

    def _chat_completions(self, payload: dict, route: Route) -> dict:
        params, dropped = self._portable(payload, route)
        token_param = ((route.deployment.token_param if route.deployment else None) or self.cfg.token_param
                       or ("max_completion_tokens" if self.type == "azure_openai" else "max_tokens"))
        if "max_tokens" in params and token_param != "max_tokens":
            params[token_param] = params.pop("max_tokens")
        body = {"model": route.provider_model,
                "messages": [{"role": m["role"], "content": _text(m.get("content"))} for m in payload["messages"]],
                **params}
        url = self.base() + "/chat/completions"

        def send() -> dict:
            data, _ = self._post_json(url, body, {**self._auth_headers()})
            choice = (data.get("choices") or [{}])[0]
            usage = data.get("usage") or {}
            return _openai_shape(content=(choice.get("message") or {}).get("content") or "",
                                 finish=choice.get("finish_reason") or "", model=data.get("model") or route.provider_model,
                                 id_=data.get("id"), provider=self.type,
                                 prompt_tokens=usage.get("prompt_tokens", 0),
                                 completion_tokens=usage.get("completion_tokens", 0), dropped=dropped)
        return with_retries(send, attempts=self.max_attempts, sleep=self.sleep, label=self.name)

    def _messages(self, payload: dict, route: Route) -> dict:
        params, dropped = self._portable(payload, route)
        system, turns = split_system(payload["messages"])
        body: dict[str, Any] = {"model": route.provider_model,
                                "max_tokens": int(params.pop("max_tokens", 4096)),
                                "messages": [{"role": t["role"], "content": t["text"]} for t in turns]}
        if system:
            body["system"] = system
        if "temperature" in params:
            body["temperature"] = params["temperature"]
        if "top_p" in params:
            body["top_p"] = params["top_p"]
        if "stop" in params:
            body["stop_sequences"] = params["stop"] if isinstance(params["stop"], list) else [params["stop"]]
        url = self.base() + "/v1/messages"

        def send() -> dict:
            headers = {"anthropic-version": ANTHROPIC_VERSION, **self._auth_headers()}
            data, _ = self._post_json(url, body, headers)
            text = "".join(b.get("text", "") for b in (data.get("content") or []) if b.get("type") == "text")
            usage = data.get("usage") or {}
            return _openai_shape(content=text, finish="length" if data.get("stop_reason") == "max_tokens" else
                                 (data.get("stop_reason") or ""), model=data.get("model") or route.provider_model,
                                 id_=data.get("id"), provider=self.type,
                                 prompt_tokens=usage.get("input_tokens", 0),
                                 completion_tokens=usage.get("output_tokens", 0), dropped=dropped)
        return with_retries(send, attempts=self.max_attempts, sleep=self.sleep, label=self.name)

    def _converse_body(self, payload: dict, route: Route) -> tuple[dict, list[str]]:
        params, dropped = self._portable(payload, route)
        system, turns = split_system(payload["messages"])
        body: dict[str, Any] = {"messages": [{"role": t["role"], "content": [{"text": t["text"]}]} for t in turns]}
        if system:
            body["system"] = [{"text": system}]
        inf: dict[str, Any] = {}
        if "max_tokens" in params:
            inf["maxTokens"] = int(params["max_tokens"])
        if "temperature" in params:
            inf["temperature"] = params["temperature"]
        if "top_p" in params:
            inf["topP"] = params["top_p"]
        if "stop" in params:
            inf["stopSequences"] = params["stop"] if isinstance(params["stop"], list) else [params["stop"]]
        if inf:
            body["inferenceConfig"] = inf
        return body, dropped

    def _converse(self, payload: dict, route: Route) -> dict:
        body, dropped = self._converse_body(payload, route)

        def shape(data: dict, request_id: Optional[str]) -> dict:
            blocks = ((data.get("output") or {}).get("message") or {}).get("content") or []
            text = "".join(b.get("text", "") for b in blocks if "text" in b)
            usage = data.get("usage") or {}
            return _openai_shape(content=text,
                                 finish="length" if data.get("stopReason") == "max_tokens" else (data.get("stopReason") or ""),
                                 model=route.provider_model, id_=request_id, provider=self.type,
                                 prompt_tokens=usage.get("inputTokens", 0),
                                 completion_tokens=usage.get("outputTokens", 0), dropped=dropped)

        if self.cfg.auth.type == "iam":
            client = self._bedrock_client()

            def send_iam() -> dict:
                try:
                    data = client.converse(modelId=route.provider_model, **body)
                except Exception as e:  # botocore is optional: classify by shape, not import
                    raise self._classify_aws_error(e)
                return shape(data, (data.get("ResponseMetadata") or {}).get("RequestId"))
            return with_retries(send_iam, attempts=self.max_attempts, sleep=self.sleep, label=self.name)

        url = f"{self.base()}/model/{quote(route.provider_model, safe='')}/converse"

        def send_key() -> dict:
            with httpx.Client(transport=self.transport, timeout=TIMEOUT) as c:
                r = c.post(url, json=body, headers=self._auth_headers())
            data = _json_or_retry(r, f"{self.name}:")
            return shape(data, r.headers.get("x-amzn-requestid"))
        return with_retries(send_key, attempts=self.max_attempts, sleep=self.sleep, label=self.name)

    def _bedrock_client(self) -> Any:
        if self.bedrock_client_factory is not None:
            return self.bedrock_client_factory(region=self.cfg.region, endpoint=self.cfg.endpoint)
        import boto3  # optional extra
        from botocore.config import Config
        return boto3.client("bedrock-runtime", region_name=self.cfg.region, endpoint_url=self.cfg.endpoint,
                            config=Config(read_timeout=300, connect_timeout=15, retries={"max_attempts": 0}))

    @staticmethod
    def _classify_aws_error(e: Exception) -> Exception:
        resp = getattr(e, "response", None) or {}
        code = (resp.get("Error") or {}).get("Code", "")
        status = (resp.get("ResponseMetadata") or {}).get("HTTPStatusCode", 0) or 0
        retryable_codes = {"ThrottlingException", "ServiceUnavailableException", "InternalServerException",
                           "ModelNotReadyException", "ModelTimeoutException"}
        name = type(e).__name__
        if code in retryable_codes or status >= 500 or name in (
                "EndpointConnectionError", "ReadTimeoutError", "ConnectTimeoutError", "ConnectionClosedError"):
            return _Retry(f"{code or name}: {str(e)[:200]}")
        return UpstreamError(f"bedrock {code or name}: {str(e)[:500]}")


def build_connections(settings: Settings, **kw: Any) -> tuple[dict[str, Connection], Optional[str]]:
    """Connections from settings, and the default connection's name. With none
    configured there is exactly one: OpenRouter at settings.base_url."""
    if not settings.connections:
        cfg = ConnectionConfig(type="openrouter", base_url=settings.base_url)
        return {"openrouter": Connection("openrouter", cfg, **kw)}, settings.default_connection or "openrouter"
    conns = {name: Connection(name, cfg, **kw) for name, cfg in settings.connections.items()}
    default = settings.default_connection or (next(iter(conns)) if len(conns) == 1 else None)
    return conns, default
