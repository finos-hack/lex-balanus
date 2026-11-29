"""Same-maker independence opt-in: install permission + a locked program policy,
enforced as "a different model", and recorded wherever it applies."""
import json
import shutil

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from conftest import REPO
from test_server import approot  # noqa: F401
from workbench import policy as policy_mod
from workbench import presets as presets_mod
from workbench import storage
from workbench.config import IndependenceConfig, Settings
from workbench.router import DiversityViolationError, ModelRouter

MSGS = [{"role": "user", "content": "check"}]
EXTRACTION = json.dumps({"item_id": "t", "objectives": [], "obligations": [], "definitions": [],
                         "interactions": [], "nothing_in_scope": True})
OPENAI_ONLY = {
    "connections": {"gov": {"type": "azure_openai", "endpoint": "https://agency.openai.azure.us",
                            "auth": {"env": "TEST_AZURE_KEY"}}},
    "default_connection": "gov",
    "deployments": {"openai/gpt-6-sol": {"model": "sol"}, "openai/gpt-6-luna": {"model": "luna"},
                    "openai/gpt-6-sol-alias": {"model": "sol"}},
}
REASON = "Our Azure Government tenant offers only OpenAI models"


def settings_with(registry, extra):
    base = registry.settings.model_dump()
    base.update(extra)
    registry.settings = Settings.model_validate(base)
    return registry


def transport():
    def handler(request):
        body = json.loads(request.content)
        text = EXTRACTION if "OUTPUT FORMAT" in body["messages"][-1]["content"] else "ok"
        return httpx.Response(200, json={"id": "x", "choices": [{"message": {"content": text}}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}})
    return httpx.MockTransport(handler)


def router(registry, **kw):
    r = ModelRouter(registry=registry, transport=transport(), sleep=lambda s: None, **kw)
    r.program_overrides = {"distill_extract": "openai/gpt-6-sol"}
    r.call("distill_extract", [{"role": "user", "content": "x"}])
    return r


# ---------------- install setting ----------------

def test_install_permission_needs_a_reason():
    with pytest.raises(ValidationError, match="needs a reason"):
        IndependenceConfig(allow_same_maker=True)
    assert IndependenceConfig().allow_same_maker is False


# ---------------- router ----------------

def test_strict_by_default_refuses_same_maker(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    r = router(settings_with(registry, OPENAI_ONLY))
    r.user_overrides["second_census"] = "openai/gpt-6-luna"
    with pytest.raises(DiversityViolationError):
        r.call("second_census", MSGS)


def test_relaxed_allows_different_model_same_maker_and_records_it(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    r = router(settings_with(registry, OPENAI_ONLY), independence="different_model",
               independence_basis=REASON + " (program policy locked by A. Owner, 2026-11-21)")
    r.user_overrides["second_census"] = "openai/gpt-6-luna"
    _, stamp = r.call("second_census", MSGS)
    ind = stamp["independence"]
    assert ind["rule"] == "different_model"
    assert ind["checked_against"]["distill_extract"] == "openai/gpt-6-sol"
    assert ind["basis"].startswith(REASON)


def test_relaxed_still_refuses_the_same_model(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    r = router(settings_with(registry, OPENAI_ONLY), independence="different_model")
    r.user_overrides["second_census"] = "openai/gpt-6-sol"
    with pytest.raises(DiversityViolationError, match="same model"):
        r.call("second_census", MSGS)


def test_relaxed_sees_through_an_alias_to_the_same_deployment(registry, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")
    r = router(settings_with(registry, OPENAI_ONLY), independence="different_model")
    r.user_overrides["second_census"] = "openai/gpt-6-sol-alias"   # different ID, same deployment
    with pytest.raises(DiversityViolationError):
        r.call("second_census", MSGS)


def test_strict_stamp_records_rule_too(registry):
    r = ModelRouter(registry=registry, transport=transport(), api_key="k", sleep=lambda s: None)
    r.program_overrides = {"distill_extract": "anthropic/claude-opus-5.5"}
    r.call("distill_extract", [{"role": "user", "content": "x"}])
    _, stamp = r.call("second_census", MSGS)
    assert stamp["independence"]["rule"] == "different_maker" and "basis" not in stamp["independence"]


# ---------------- program policy ----------------

def test_policy_opt_in_requires_install_permission(registry, tmp_path):
    storage.init_program(tmp_path, "p")
    pdir = tmp_path / "programs" / "p"
    with pytest.raises(policy_mod.PolicyError, match="does not permit"):
        policy_mod.set_independence(pdir, "p", registry, "different_model")


def test_policy_opt_in_counts_only_once_locked_and_while_permitted(registry, tmp_path):
    settings_with(registry, {"independence": {"allow_same_maker": True, "reason": REASON}})
    storage.init_program(tmp_path, "p")
    pdir = tmp_path / "programs" / "p"
    doc, _ = policy_mod.set_independence(pdir, "p", registry, "different_model")
    assert policy_mod.effective_independence(doc, registry.settings) == "different_maker"   # provisional
    h_strict = policy_mod._hash({**doc, "independence": "different_maker"})
    doc = policy_mod.ratify(pdir, "p", "A. Owner", "only one maker here", resolved_models={},
                            settings=registry.settings)
    assert doc["hash"] != h_strict and doc["independence_basis"] == REASON
    assert policy_mod.effective_independence(doc, registry.settings) == "different_model"
    with pytest.raises(policy_mod.PolicyLocked):
        policy_mod.set_independence(pdir, "p", registry, "different_maker")
    registry.settings.independence = IndependenceConfig()                  # administrator revokes
    assert policy_mod.effective_independence(doc, registry.settings) == "different_maker"


def test_ratify_refused_if_permission_withdrawn_first(registry, tmp_path):
    settings_with(registry, {"independence": {"allow_same_maker": True, "reason": REASON}})
    storage.init_program(tmp_path, "p")
    pdir = tmp_path / "programs" / "p"
    policy_mod.set_independence(pdir, "p", registry, "different_model")
    registry.settings.independence = IndependenceConfig()
    with pytest.raises(policy_mod.PolicyError, match="no longer permits"):
        policy_mod.ratify(pdir, "p", "A. Owner", "x", resolved_models={}, settings=registry.settings)


def test_lab_preset_keeps_checks_on_the_same_maker_when_opted_in(registry):
    strict, _ = presets_mod.resolve_preset(registry, "lab", "openai")
    relaxed, notes = presets_mod.resolve_preset(registry, "lab", "openai", independence="different_model")
    assert presets_mod.family(strict["second_census"]) != "openai"          # moved to another maker
    assert presets_mod.family(relaxed["second_census"]) == "openai"         # stays with OpenAI...
    assert relaxed["second_census"] != relaxed["distill_extract"]           # ...on a different model
    assert any("same maker" in n for n in notes)


# ---------------- server ----------------

@pytest.fixture()
def app_factory(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_AZURE_KEY", "k")

    def make(allow: bool):
        root = tmp_path / ("allow" if allow else "deny")
        root.mkdir()
        shutil.copy(REPO / "models.yaml", root / "models.yaml")
        skill = root / "skills" / "purpose-elicitation"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# test\n")
        doc = yaml.safe_load((root / "models.yaml").read_text())
        doc["settings"]["contracts_dirs"] = [f"{REPO}/src/workbench/contracts", f"{REPO.parent}/spec/schemas"]
        doc["settings"].update(OPENAI_ONLY)
        if allow:
            doc["settings"]["independence"] = {"allow_same_maker": True, "reason": REASON}
        (root / "models.yaml").write_text(yaml.safe_dump(doc))
        from workbench.server import create_app
        app = create_app(root=root, transport=transport(), api_key=None)
        return TestClient(app), app
    return make


def test_server_opt_in_flow_is_logged(app_factory):
    client, app = app_factory(True)
    assert client.get("/api/models").json()["independence"] == {"allow_same_maker": True, "reason": REASON}
    client.post("/api/programs", json={"program_id": "p1"})
    r = client.post("/api/programs/p1/policy/independence", json={"mode": "different_model"})
    assert r.status_code == 200 and r.json()["policy"]["independence"] == "different_model"
    r = client.post("/api/programs/p1/policy/ratify",
                    json={"name": "A. Owner", "role": "Program Owner", "rationale": "Only OpenAI in our tenant"})
    assert r.status_code == 200
    log = storage.read_decisions(app.state.wb.pdir("p1"))
    assert "different model from the same maker" in log[-1]["decision"] and REASON in log[-1]["decision"]
    r = client.post("/api/programs/p1/policy/independence", json={"mode": "different_maker"})
    assert r.status_code == 409                                              # locked


def test_server_refuses_opt_in_without_install_permission(app_factory):
    client, _ = app_factory(False)
    client.post("/api/programs", json={"program_id": "p1"})
    r = client.post("/api/programs/p1/policy/independence", json={"mode": "different_model"})
    assert r.status_code == 400 and "does not permit" in r.json()["detail"]
    r = client.post("/api/programs/p1/policy/independence", json={"mode": "sometimes"})
    assert r.status_code == 400


# ---------------- end to end: the refactor's effect classifier ----------------

def _refactor_app(approot, *, allow: bool, opt_in: bool):
    """A program whose drafter (operation_propose) and classifier
    (effect_classify_assist) are both OpenAI models, as in an OpenAI-only tenant."""
    import test_refactor as tr
    from workbench.server import create_app
    text = (approot / "models.yaml").read_text()
    if allow:
        text = text.replace("settings:\n", "settings:\n  independence:\n    allow_same_maker: true\n"
                                           f"    reason: {REASON}\n", 1)
    (approot / "models.yaml").write_text(text)
    (approot / "data").mkdir(exist_ok=True)
    shutil.copy(REPO / "data" / "aml-program-rules-slice.json", approot / "data" / "aml-program-rules-slice.json")
    items = json.load(open(REPO / "data" / "aml-program-rules-slice.json"))["items"]
    proposal = json.loads(json.dumps(tr.PROPOSAL))
    proposal["operations"][0]["targets"] = [{"item_id": items[0]["item_id"], "element_ref": None}]

    def handler(request):
        payload = json.loads(request.content)
        last = payload["messages"][-1]["content"]
        content = (json.dumps(proposal) if "OperationProposal" in last else
                   json.dumps(dict(tr.CLASSIFICATION, draft_effect_class="codify")))
        return httpx.Response(200, json={"id": "g", "model": payload["model"], "provider": "T",
                                         "choices": [{"message": {"content": content}}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.0}})
    c = TestClient(create_app(root=approot, transport=httpx.MockTransport(handler), api_key="test-key"))
    c.post("/api/programs", json={"program_id": "p1"})
    ps = json.loads(json.dumps(tr.MIN_PS)); ps["program_id"] = "p1"; ps["status"] = "ratified"
    (approot / "programs/p1/governed/purpose_statement.json").write_text(json.dumps(ps))
    c.post("/api/programs/p1/manifest/import", json={"slice_id": "aml-program-rules-slice"})
    c.post("/api/programs/p1/policy/override", json={"task_id": "operation_propose", "model": "openai/gpt-6-sol"})
    c.post("/api/programs/p1/policy/override", json={"task_id": "effect_classify_assist", "model": "openai/gpt-6-luna"})
    if opt_in:
        assert c.post("/api/programs/p1/policy/independence", json={"mode": "different_model"}).status_code == 200
    c.post("/api/programs/p1/policy/ratify", json={"name": "M. Owner", "role": "Program Owner", "rationale": "r"})
    c.post("/api/programs/p1/manifest/freeze", json={"name": "M", "role": "Corpus Steward", "rationale": "r"})
    man = c.get("/api/programs/p1/manifest").json()
    gov = approot / "programs/p1/governed"
    (gov / "blueprint").mkdir(parents=True, exist_ok=True)
    (gov / "corpus_texts").mkdir(parents=True, exist_ok=True)
    for it in man["items"]:
        (gov / f"corpus_texts/{it['item_id']}.txt").write_text(tr.SOURCE)
        ex = {"item_id": it["item_id"], "nothing_in_scope": False, "objectives": [], "obligations": [],
              "definitions": [], "interactions": []}
        (gov / f"blueprint/{it['item_id']}.json").write_text(json.dumps(ex))
    (gov / "registers").mkdir(exist_ok=True)
    finding = dict(tr.FINDING, locations=[{"item_id": items[0]["item_id"], "quote": "q"}])
    (gov / "registers/defects.json").write_text(json.dumps({"runs": {"defects-x": {"findings": [finding]}}}))
    return c


def _classifier_stamps(approot):
    p = approot / "runs" / "stamps.jsonl"
    rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    return [s for s in rows if s["task_id"] == "effect_classify_assist"]


def test_e2e_classifier_refused_without_opt_in(approot):  # noqa: F811
    c = _refactor_app(approot, allow=True, opt_in=False)
    r = c.post("/api/programs/p1/refactor/propose", json={"limit": 5})
    assert _classifier_stamps(approot) == []        # the classifier never ran on the drafter's maker
    assert r.json()["findings_errors"] == ["defects-x#0"]
    recorded = (approot / "programs/p1/governed/registers/operations.json").read_text()
    assert "Model diversity rule" in recorded       # the reason is kept with the finding


def test_e2e_classifier_runs_under_locked_opt_in_and_is_stamped(approot):  # noqa: F811
    c = _refactor_app(approot, allow=True, opt_in=True)
    r = c.post("/api/programs/p1/refactor/propose", json={"limit": 5})
    assert r.status_code == 200, r.text
    (stamp,) = _classifier_stamps(approot)
    assert stamp["model_served"] == "openai/gpt-6-luna"
    assert stamp["independence"]["rule"] == "different_model"
    assert stamp["independence"]["checked_against"] == {"operation_propose": "openai/gpt-6-sol"}
    assert REASON in stamp["independence"]["basis"] and "M. Owner" in stamp["independence"]["basis"]


def test_exports_carry_the_weaker_independence_notice(approot):  # noqa: F811
    import io
    import zipfile
    c = _refactor_app(approot, allow=True, opt_in=True)
    page = c.get("/api/programs/p1/blueprint/render").text
    assert "Weaker independence check" in page and REASON in page
    z = zipfile.ZipFile(io.BytesIO(c.get("/api/programs/p1/package").content))
    cover = next(n for n in z.namelist() if n.endswith("/index.html"))
    assert "Weaker independence check" in z.read(cover).decode()


def test_no_notice_under_the_strict_rule(approot):  # noqa: F811
    c = _refactor_app(approot, allow=True, opt_in=False)
    assert "Weaker independence check" not in c.get("/api/programs/p1/blueprint/render").text
