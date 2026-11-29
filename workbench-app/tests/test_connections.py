"""Model connections: Azure OpenAI, Claude via the Messages API (Foundry /
Anthropic / Bedrock), Amazon Bedrock Converse, and the checks that must hold
whichever one is used. All network traffic is simulated."""
import json
import shutil

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from conftest import REPO, make_response
from workbench.config import Settings
from workbench.router import (
    BudgetExceededError,  # noqa: F401
    DiversityViolationError,
    MissingAPIKeyError,
    ModelRouter,
    RoutingError,
    SensitiveTaskPolicyError,
    UpstreamError,
)

MSGS = [{"role": "system", "content": "You are careful."}, {"role": "user", "content": "hello"}]

AZURE_GOV = {
    "connections": {
        "agency-azure": {"type": "azure_openai", "endpoint": "https://agency.openai.azure.us",
                         "auth": {"type": "api_key", "env": "TEST_AZURE_KEY"}},
    },
    "default_connection": "agency-azure",
    "deployments": {
        "openai/gpt-6-sol": {"model": "lexb-gpt56-sol", "family": "openai"},
        "openai/gpt-6-luna": {"model": "lexb-gpt56-luna", "family": "openai"},
        "agency-gpt": {"model": "lexb-gpt56-sol-2", "family": "openai"},   # an ID with no maker prefix
    },
    "prices": {"lexb-gpt56-sol": {"input": 2.0, "output": 10.0}},
}


def with_settings(registry, extra: dict):
    base = registry.settings.model_dump()
    base.update(extra)
    registry.settings = Settings.model_validate(base)
    return registry


def mk(registry, transport=None, **kw):
    kw.setdefault("api_key", "test-key")
    kw.setdefault("sleep", lambda s: None)
    return ModelRouter(registry=registry, transport=transport, **kw)


def chat_ok(captured: list, content="ok"):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append({"url": str(request.url), "headers": dict(request.headers), "body": body})
        return httpx.Response(200, json={"id": "chatcmpl-1", "model": body["model"],
                                         "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 1000, "completion_tokens": 100}})
    return httpx.MockTransport(handler)


# ---------------- configuration ----------------

def test_no_connections_means_openrouter_as_before(registry):
    r = mk(registry)
    route = r.route("anthropic/claude-opus-5.5")
    assert route.connection.type == "openrouter" and route.provider_model == "anthropic/claude-opus-5.5"


def test_secrets_rejected_in_models_yaml():
    with pytest.raises(ValidationError, match="secrets must not be written"):
        Settings.model_validate({"connections": {"x": {"type": "azure_openai", "endpoint": "https://a",
                                                       "api_key": "sk-live"}}})
    with pytest.raises(ValidationError, match="secrets must not be written"):
        Settings.model_validate({"connections": {"x": {"type": "anthropic", "auth": {"key": "sk"}}}})


def test_unknown_connection_reference_rejected():
    with pytest.raises(ValidationError, match="unknown connection"):
        Settings.model_validate({"connections": {"a": {"type": "bedrock", "region": "us-east-1"}},
                                 "deployments": {"m/x": {"model": "x", "connection": "b"}}})


def test_unmapped_model_fails_before_network(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    calls = []
    r = mk(with_settings(registry, AZURE_GOV), chat_ok(calls))
    with pytest.raises(RoutingError, match="no entry under settings.deployments"):
        r.call("intake_interview", MSGS)  # default anthropic/claude-sonnet-5: not deployed here
    assert calls == [] and r.run_records == []


# ---------------- Azure OpenAI ----------------

def test_azure_openai_request_and_stamp(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "azure-secret")
    calls = []
    r = mk(with_settings(registry, AZURE_GOV), chat_ok(calls))
    r.user_overrides["render_prose"] = "openai/gpt-6-sol"
    out, stamp = r.call("render_prose", MSGS)
    c = calls[0]
    assert c["url"] == "https://agency.openai.azure.us/openai/v1/chat/completions"
    assert c["headers"]["api-key"] == "azure-secret" and "authorization" not in c["headers"]
    assert c["body"]["model"] == "lexb-gpt56-sol"
    assert "max_completion_tokens" in c["body"] and "max_tokens" not in c["body"]
    for k in ("provider", "usage", "models"):
        assert k not in c["body"]                      # no OpenRouter-only fields
    assert stamp["provider"] == "azure_openai" and stamp["connection"] == "agency-azure"
    assert stamp["endpoint"] == "agency.openai.azure.us" and stamp["deployment"] == "lexb-gpt56-sol"
    assert stamp["model_served"] == "openai/gpt-6-sol"
    assert stamp["cost_basis"] == "price_table"
    assert stamp["cost"]["usd"] == pytest.approx((1000 * 2.0 + 100 * 10.0) / 1e6)
    assert "azure-secret" not in json.dumps(stamp)


def test_azure_government_managed_identity_scope(registry):
    scopes, calls = [], []
    cfg = json.loads(json.dumps(AZURE_GOV))
    cfg["connections"]["agency-azure"]["auth"] = {"type": "managed_identity"}
    r = mk(with_settings(registry, cfg), chat_ok(calls),
           token_provider=lambda scope: scopes.append(scope) or "entra-token")
    r.user_overrides["render_prose"] = "openai/gpt-6-sol"
    r.call("render_prose", MSGS)
    assert scopes == ["https://cognitiveservices.azure.us/.default"]
    assert calls[0]["headers"]["authorization"] == "Bearer entra-token"


def test_temperature_dropped_where_unsupported_and_recorded(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    cfg = json.loads(json.dumps(AZURE_GOV))
    cfg["deployments"]["openai/gpt-6-sol"]["supports_temperature"] = False
    calls = []
    r = mk(with_settings(registry, cfg), chat_ok(calls))
    r.user_overrides["render_prose"] = "openai/gpt-6-sol"
    _, stamp = r.call("render_prose", MSGS)
    assert "temperature" not in calls[0]["body"]
    assert stamp["params_dropped"] == ["temperature"]
    assert stamp["params"]["temperature"] is not None   # the configured params are still recorded


def test_missing_key_env_fails_before_network(registry, monkeypatch):
    monkeypatch.delenv("TEST_AZURE_KEY", raising=False)
    calls = []
    r = mk(with_settings(registry, AZURE_GOV), chat_ok(calls))
    r.user_overrides["render_prose"] = "openai/gpt-6-sol"
    with pytest.raises(MissingAPIKeyError, match="TEST_AZURE_KEY"):
        r.call("render_prose", MSGS)
    assert calls == []


# ---------------- privacy: fail closed ----------------

def test_sensitive_task_refused_unless_zdr_confirmed(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    calls = []
    r = mk(with_settings(registry, AZURE_GOV), chat_ok(calls))
    r.user_overrides["intake_interview"] = "openai/gpt-6-sol"
    with pytest.raises(SensitiveTaskPolicyError, match="not confirmed as zero-data-retention"):
        r.call("intake_interview", MSGS)
    assert calls == []

    cfg = json.loads(json.dumps(AZURE_GOV))
    cfg["connections"]["agency-azure"]["zdr_confirmed"] = True
    cfg["connections"]["agency-azure"]["zdr_basis"] = "Modified abuse monitoring approved (case 123)"
    r2 = mk(with_settings(registry, cfg), chat_ok(calls))
    r2.user_overrides["intake_interview"] = "openai/gpt-6-sol"
    r2.call("intake_interview", MSGS)
    assert len(calls) == 1


def test_sensitive_fallback_never_lands_on_unconfirmed_connection(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    monkeypatch.setenv("TEST_FOUNDRY_KEY", "k")
    cfg = {
        "connections": {
            "claude": {"type": "anthropic", "base_url": "https://agency.services.ai.azure.com/anthropic",
                       "auth": {"env": "TEST_FOUNDRY_KEY"}, "zdr_confirmed": True,
                       "zdr_basis": "Enterprise agreement, no retention"},
            "gpt": {"type": "azure_openai", "endpoint": "https://agency.openai.azure.com",
                    "auth": {"env": "TEST_AZURE_KEY"}},            # not confirmed
        },
        "default_connection": "claude",
        "deployments": {"anthropic/claude-sonnet-5": {"model": "claude-sonnet-5"},
                        "openai/gpt-6-luna": {"model": "gpt-luna", "connection": "gpt"}},
    }
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error"}})
    r = mk(with_settings(registry, cfg), httpx.MockTransport(handler))
    with pytest.raises(UpstreamError):
        r.call("intake_interview", MSGS)
    assert seen and all("services.ai.azure.com" in u for u in seen)   # never tried the unconfirmed GPT route


# ---------------- Claude via the Messages API ----------------

def test_claude_on_foundry_messages_api(registry, monkeypatch):
    monkeypatch.setenv("TEST_FOUNDRY_KEY", "foundry-secret")
    cfg = {"connections": {"foundry": {"type": "anthropic",
                                       "base_url": "https://agency.services.ai.azure.com/anthropic",
                                       "auth": {"env": "TEST_FOUNDRY_KEY"}}},
           "deployments": {"anthropic/claude-opus-5.5": {"model": "claude-opus-5-5"}}}
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append({"url": str(request.url), "headers": dict(request.headers), "body": body})
        return httpx.Response(200, json={"id": "msg_1", "model": body["model"], "stop_reason": "end_turn",
                                         "content": [{"type": "text", "text": "hi"}],
                                         "usage": {"input_tokens": 7, "output_tokens": 3}})
    r = mk(with_settings(registry, cfg), httpx.MockTransport(handler))
    r.user_overrides["render_prose"] = "anthropic/claude-opus-5.5"
    out, stamp = r.call("render_prose", MSGS)
    c = calls[0]
    assert c["url"] == "https://agency.services.ai.azure.com/anthropic/v1/messages"
    assert c["headers"]["x-api-key"] == "foundry-secret" and c["headers"]["anthropic-version"] == "2023-06-01"
    assert c["body"]["system"] == "You are careful."
    assert c["body"]["messages"] == [{"role": "user", "content": "hello"}]
    assert isinstance(c["body"]["max_tokens"], int)
    assert out == "hi" and stamp["request_id"] == "msg_1" and stamp["provider"] == "anthropic"
    assert stamp["cost"] == {"prompt_tokens": 7, "completion_tokens": 3, "usd": 0.0}
    assert stamp["cost_basis"] == "unpriced"


def test_messages_truncation_triggers_bigger_retry(registry, monkeypatch, tmp_path):
    """stop_reason max_tokens maps to finish 'length', so structured-output
    repair re-runs with more room instead of 'fixing' a truncated blob."""
    monkeypatch.setenv("TEST_FOUNDRY_KEY", "k")
    cfg = {"connections": {"foundry": {"type": "anthropic", "base_url": "https://x.services.ai.azure.com/anthropic",
                                       "auth": {"env": "TEST_FOUNDRY_KEY"}}},
           "deployments": {"anthropic/claude-opus-5.5": {"model": "claude-opus-5-5"}}}
    bodies = []
    good = json.dumps({"item_id": "t", "objectives": [], "obligations": [], "definitions": [],
                       "interactions": [], "nothing_in_scope": True})

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            return httpx.Response(200, json={"id": "m1", "stop_reason": "max_tokens",
                                             "content": [{"type": "text", "text": '{"item_id": "t", "obj'}],
                                             "usage": {"input_tokens": 1, "output_tokens": 1}})
        return httpx.Response(200, json={"id": "m2", "stop_reason": "end_turn",
                                         "content": [{"type": "text", "text": good}],
                                         "usage": {"input_tokens": 1, "output_tokens": 1}})
    r = mk(with_settings(registry, cfg), httpx.MockTransport(handler))
    _, stamp = r.call("distill_extract", [{"role": "user", "content": "extract"}])
    assert stamp["repair_attempts"] == 1
    assert bodies[1]["max_tokens"] == bodies[0]["max_tokens"] * 2 or bodies[1]["max_tokens"] == 64000


# ---------------- Amazon Bedrock ----------------

BEDROCK_GOV = {
    "connections": {"aws": {"type": "bedrock", "region": "us-gov-west-1",
                            "auth": {"type": "api_key", "env": "TEST_BEDROCK_KEY"}}},
    "deployments": {"anthropic/claude-sonnet-5": {"model": "us-gov.anthropic.claude-sonnet-5-v1:0"}},
    "prices": {"us-gov.anthropic.claude-sonnet-5-v1:0": {"input": 3.0, "output": 15.0}},
}


def converse_response(text="ok", stop="end_turn"):
    return {"output": {"message": {"role": "assistant", "content": [{"text": text}]}},
            "stopReason": stop, "usage": {"inputTokens": 2000, "outputTokens": 200, "totalTokens": 2200}}


def test_bedrock_converse_with_api_key_in_govcloud(registry, monkeypatch):
    monkeypatch.setenv("TEST_BEDROCK_KEY", "bedrock-secret")
    calls = []

    def handler(request):
        calls.append({"url": str(request.url), "headers": dict(request.headers),
                      "body": json.loads(request.content)})
        return httpx.Response(200, json=converse_response("hi"), headers={"x-amzn-requestid": "req-9"})
    r = mk(with_settings(registry, BEDROCK_GOV), httpx.MockTransport(handler))
    r.user_overrides["render_prose"] = "anthropic/claude-sonnet-5"
    out, stamp = r.call("render_prose", MSGS)
    c = calls[0]
    assert c["url"] == ("https://bedrock-runtime.us-gov-west-1.amazonaws.com/model/"
                        "us-gov.anthropic.claude-sonnet-5-v1%3A0/converse")
    assert c["headers"]["authorization"] == "Bearer bedrock-secret"
    assert c["body"]["system"] == [{"text": "You are careful."}]
    assert c["body"]["messages"] == [{"role": "user", "content": [{"text": "hello"}]}]
    assert set(c["body"]["inferenceConfig"]) == {"maxTokens", "temperature"}
    assert out == "hi" and stamp["request_id"] == "req-9"
    assert stamp["region"] == "us-gov-west-1" and stamp["provider"] == "bedrock"
    assert stamp["cost"]["usd"] == pytest.approx((2000 * 3.0 + 200 * 15.0) / 1e6)


class FakeBedrock:
    """Stands in for boto3's bedrock-runtime client."""
    def __init__(self, failures=0):
        self.failures, self.calls = failures, []

    def converse(self, **kw):
        self.calls.append(kw)
        if len(self.calls) <= self.failures:
            err = Exception("Rate exceeded")
            err.response = {"Error": {"Code": "ThrottlingException"},
                            "ResponseMetadata": {"HTTPStatusCode": 429}}
            raise err
        return {**converse_response("from-iam"), "ResponseMetadata": {"RequestId": "rid-1"}}


def test_bedrock_iam_retries_throttling(registry):
    cfg = json.loads(json.dumps(BEDROCK_GOV))
    cfg["connections"]["aws"]["auth"] = {"type": "iam"}
    fake = FakeBedrock(failures=2)
    r = mk(with_settings(registry, cfg), bedrock_client_factory=lambda **kw: fake)
    r.user_overrides["render_prose"] = "anthropic/claude-sonnet-5"
    out, stamp = r.call("render_prose", MSGS)
    assert out == "from-iam" and len(fake.calls) == 3
    assert fake.calls[0]["modelId"] == "us-gov.anthropic.claude-sonnet-5-v1:0"
    assert stamp["request_id"] == "rid-1"


def test_bedrock_validation_error_not_retried(registry):
    cfg = json.loads(json.dumps(BEDROCK_GOV))
    cfg["connections"]["aws"]["auth"] = {"type": "iam"}

    class Bad(FakeBedrock):
        def converse(self, **kw):
            self.calls.append(kw)
            err = Exception("bad model")
            err.response = {"Error": {"Code": "ValidationException"}, "ResponseMetadata": {"HTTPStatusCode": 400}}
            raise err
    fake = Bad()
    r = mk(with_settings(registry, cfg), bedrock_client_factory=lambda **kw: fake)
    r.user_overrides["render_prose"] = "anthropic/claude-sonnet-5"
    with pytest.raises(UpstreamError, match="ValidationException"):
        r.call("render_prose", MSGS)
    assert len(fake.calls) == 1


# ---------------- fallbacks, diversity, budget ----------------

def test_client_side_fallback_recorded(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body["model"])
        if body["model"] == "lexb-gpt56-sol":
            return httpx.Response(404, json={"error": {"code": "DeploymentNotFound"}})
        return httpx.Response(200, json={"id": "c2", "choices": [{"message": {"content": "ok"}}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}})
    r = mk(with_settings(registry, AZURE_GOV), httpx.MockTransport(handler))
    r.user_overrides["render_prose"] = "openai/gpt-6-sol"
    registry.tasks["render_prose"].fallbacks = ["openai/gpt-6-luna"]
    _, stamp = r.call("render_prose", MSGS)
    assert seen == ["lexb-gpt56-sol", "lexb-gpt56-luna"]
    assert stamp["model_requested"] == "openai/gpt-6-sol"
    assert stamp["model_served"] == "openai/gpt-6-luna"
    assert stamp["deployment"] == "lexb-gpt56-luna"
    assert stamp["fallback_history"] == ["openai/gpt-6-sol"]


def test_diversity_uses_declared_family_of_deployment(registry, monkeypatch):
    """A model ID with no maker prefix takes its family from the deployment, so
    the independent check cannot slip onto the same maker under another name."""
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    calls = []
    r = mk(with_settings(registry, AZURE_GOV), chat_ok(calls, content=json.dumps(
        {"item_id": "t", "objectives": [], "obligations": [], "definitions": [], "interactions": [],
         "nothing_in_scope": True})), program_overrides={"distill_extract": "openai/gpt-6-sol"})
    r.call("distill_extract", [{"role": "user", "content": "x"}])
    r.user_overrides["second_census"] = "agency-gpt"
    with pytest.raises(DiversityViolationError):
        r.call("second_census", MSGS)


def test_cross_family_aliasing_rejected():
    with pytest.raises(ValidationError, match="map each model ID only to a deployment of that maker"):
        Settings.model_validate({"connections": {"a": {"type": "azure_openai", "endpoint": "https://a"}},
                                 "deployments": {"anthropic/claude-opus-5.5": {"model": "gpt", "family": "openai"}}})


def test_budget_requires_a_price(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    calls = []
    r = mk(with_settings(registry, AZURE_GOV), chat_ok(calls), budget_usd=5.0)
    r.user_overrides["render_prose"] = "openai/gpt-6-luna"            # no price configured
    with pytest.raises(RoutingError, match="no price"):
        r.call("render_prose", MSGS)
    assert calls == []


def test_openrouter_unchanged_when_connections_absent(registry):
    captured = {}

    def handler(request):
        captured.update(json.loads(request.content))
        return httpx.Response(200, json=make_response(model=captured["model"]))
    r = mk(registry, httpx.MockTransport(handler))
    _, stamp = r.call("intake_interview", MSGS)
    assert captured["provider"] == {"data_collection": "deny", "zdr": True}
    assert stamp["connection"] == "openrouter" and stamp["cost_basis"] == "provider_reported"
    assert stamp["endpoint"] == "openrouter.ai"


# ---------------- server ----------------

@pytest.fixture()
def azure_app(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    shutil.copy(REPO / "models.yaml", tmp_path / "models.yaml")
    skill = tmp_path / "skills" / "purpose-elicitation"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("# test\n")
    doc = yaml.safe_load((tmp_path / "models.yaml").read_text())
    doc["settings"]["contracts_dirs"] = [f"{REPO}/src/workbench/contracts", f"{REPO.parent}/spec/schemas"]
    doc["settings"].update(AZURE_GOV)
    (tmp_path / "models.yaml").write_text(yaml.safe_dump(doc))
    from workbench.server import create_app
    return TestClient(create_app(root=tmp_path, transport=chat_ok([]), api_key=None))


def test_models_api_reports_routes_and_rejects_unroutable_override(azure_app):
    data = azure_app.get("/api/models").json()
    assert data["routes"]["openai/gpt-6-sol"] == {"connection": "agency-azure", "type": "azure_openai",
                                                  "model": "lexb-gpt56-sol"}
    assert data["routes"]["anthropic/claude-sonnet-5"] is None
    r = azure_app.post("/api/models/override", json={"task_id": "render_prose", "model": "x-ai/grok-4.7"})
    assert r.status_code == 400 and "no route" in r.json()["detail"]
    r = azure_app.post("/api/models/override", json={"task_id": "render_prose", "model": "openai/gpt-6-sol"})
    assert r.status_code == 200


# ---------------- transport security and ZDR attestation ----------------

def test_zdr_confirmed_requires_a_basis():
    with pytest.raises(ValidationError, match="zdr_basis"):
        Settings.model_validate({"connections": {"a": {"type": "azure_openai", "endpoint": "https://a",
                                                       "zdr_confirmed": True}}})


def _self_hosted(base_url, **extra):
    return {"connections": {"in-house": {"type": "openai_compatible", "base_url": base_url,
                                         "auth": {"type": "none"}, "zdr_confirmed": True,
                                         "zdr_basis": "Our own server; nothing retained",
                                         "zdr_reviewed_on": "2026-11-01", **extra}},
            "deployments": {"in-house-llama": {"model": "llama", "family": "meta"}}}


def test_sensitive_task_refuses_plain_http_to_another_host(registry):
    calls = []
    r = mk(with_settings(registry, _self_hosted("http://models.internal:8000/v1")), chat_ok(calls))
    r.user_overrides["intake_interview"] = "in-house-llama"
    with pytest.raises(SensitiveTaskPolicyError, match="needs TLS"):
        r.call("intake_interview", MSGS)
    assert calls == []
    r.user_overrides["render_prose"] = "in-house-llama"       # non-sensitive work is not blocked
    r.call("render_prose", MSGS)
    assert len(calls) == 1


@pytest.mark.parametrize("base,extra", [("http://localhost:8000/v1", {}),
                                        ("https://models.internal/v1", {}),
                                        ("http://models.internal:8000/v1", {"allow_insecure_http": True})])
def test_sensitive_task_allowed_over_tls_localhost_or_explicit_opt_in(registry, base, extra):
    calls = []
    r = mk(with_settings(registry, _self_hosted(base, **extra)), chat_ok(calls))
    r.user_overrides["intake_interview"] = "in-house-llama"
    _, stamp = r.call("intake_interview", MSGS)
    assert stamp["privacy"] == {"zdr": "attested_by_connection", "basis": "Our own server; nothing retained",
                                "reviewed_on": "2026-11-01"}


def test_openrouter_sensitive_stamp_records_per_call_zdr(registry):
    r = mk(registry, httpx.MockTransport(lambda req: httpx.Response(
        200, json=make_response(model=json.loads(req.content)["model"]))))
    _, stamp = r.call("intake_interview", MSGS)
    assert stamp["privacy"]["zdr"] == "requested_per_call"
    _, stamp = r.call("render_prose", MSGS)
    assert "privacy" not in stamp
