"""Hosted use: the shared password gate, the health check, and the commit stamp."""
import base64

import pytest
from fastapi.testclient import TestClient

from test_server import approot, transport  # noqa: F401 — fixtures
from workbench.server import create_app


def _auth(pw, user="facilitator"):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}


@pytest.fixture()
def gated(approot, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WORKBENCH_PASSWORD", "s3cret-pw")
    return TestClient(create_app(root=approot, transport=transport(), api_key="test-key"))


def test_no_password_set_leaves_app_open(approot, monkeypatch):  # noqa: F811
    monkeypatch.delenv("WORKBENCH_PASSWORD", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    c = TestClient(create_app(root=approot, transport=transport(), api_key="test-key"))
    assert c.get("/api/programs").status_code == 200


def test_password_required(gated):
    r = gated.get("/api/programs")
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Basic")
    assert gated.get("/").status_code == 401


def test_wrong_password_refused(gated):
    assert gated.get("/api/programs", headers=_auth("nope")).status_code == 401
    bad = {"Authorization": "Basic !!!not-base64"}
    assert gated.get("/api/programs", headers=bad).status_code == 401


def test_right_password_any_user(gated):
    assert gated.get("/api/programs", headers=_auth("s3cret-pw")).status_code == 200
    assert gated.get("/api/programs", headers=_auth("s3cret-pw", user="")).status_code == 200


def test_writes_are_gated_too(gated):
    assert gated.post("/api/programs", json={"program_id": "grp-1"}).status_code == 401
    ok = gated.post("/api/programs", json={"program_id": "grp-1"}, headers=_auth("s3cret-pw"))
    assert ok.status_code == 200


def test_health_check_is_open(gated):
    r = gated.get("/healthz")
    assert r.status_code == 200 and r.json()["ok"] is True
    from workbench import __version__
    assert r.json()["version"] == __version__


def test_render_refuses_to_start_without_password(approot, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("WORKBENCH_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="WORKBENCH_PASSWORD"):
        create_app(root=approot, transport=transport(), api_key="test-key")


def test_commit_stamp_falls_back_to_render(monkeypatch, registry, ok_transport):
    from workbench.router import ModelRouter
    monkeypatch.delenv("WORKBENCH_COMMIT", raising=False)
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abc1234")
    r = ModelRouter(registry=registry, transport=ok_transport, api_key="k", sleep=lambda s: None)
    _, stamp = r.call("claim_verify", [{"role": "user", "content": "hi"}])
    assert stamp["app_commit"] == "abc1234"


def test_hosted_home_opens_new_interface(gated):
    r = gated.get("/", headers=_auth("s3cret-pw"), follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/v2"
    assert gated.get("/v2", headers=_auth("s3cret-pw")).status_code == 200


def test_local_home_stays_classic(approot, monkeypatch):  # noqa: F811
    for k in ("WORKBENCH_PASSWORD", "RENDER", "WORKBENCH_HOME"):
        monkeypatch.delenv(k, raising=False)
    c = TestClient(create_app(root=approot, transport=transport(), api_key="test-key"))
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]


def test_home_can_be_set_explicitly(approot, monkeypatch):  # noqa: F811
    monkeypatch.delenv("WORKBENCH_PASSWORD", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setenv("WORKBENCH_HOME", "v2")
    c = TestClient(create_app(root=approot, transport=transport(), api_key="test-key"))
    assert c.get("/", follow_redirects=False).headers["location"] == "/v2"
