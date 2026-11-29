"""Shared-instance safety (spec 51 §3): per-call program settings, program-scoped
independence history, one change at a time per program, no duplicate decision IDs."""
import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import make_response
from test_server import approot  # noqa: F401
from workbench import server as server_mod
from workbench import storage
from workbench.router import ModelRouter

MSGS = [{"role": "user", "content": "x"}]


def slow_echo():
    def handler(request):
        body = json.loads(request.content)
        time.sleep(0.05)   # force the two calls to overlap
        return httpx.Response(200, json=make_response(model=body["model"]))
    return httpx.MockTransport(handler)


def test_concurrent_calls_keep_their_own_program_models(registry):
    r = ModelRouter(registry=registry, transport=slow_echo(), api_key="k", sleep=lambda s: None)
    out = {}
    start = threading.Barrier(2)

    def run(pid, model):
        start.wait()
        _, stamp = r.call("render_prose", MSGS, program_id=pid, program_overrides={"render_prose": model})
        out[pid] = (stamp["model_requested"], stamp["resolution_source"])

    ts = [threading.Thread(target=run, args=("a", "openai/gpt-6-sol")),
          threading.Thread(target=run, args=("b", "anthropic/claude-sonnet-5"))]
    for t in ts: t.start()
    for t in ts: t.join()
    assert out == {"a": ("openai/gpt-6-sol", "program_override"),
                   "b": ("anthropic/claude-sonnet-5", "program_override")}
    assert r.program_overrides == {}                     # shared state never touched


def test_independence_history_is_per_program(registry):
    r = ModelRouter(registry=registry, transport=slow_echo(), api_key="k", sleep=lambda s: None)
    # Program A extracts with OpenAI; that must not constrain program B's check.
    r.call("render_prose", MSGS, program_id="a")
    r._history.append(("a", "distill_extract", "openai/gpt-6-sol"))
    _, stamp = r.call("second_census", MSGS, program_id="b",
                      program_overrides={"second_census": "openai/gpt-6-sol"})
    assert stamp["independence"]["checked_against"]["distill_extract"] != "openai/gpt-6-sol"


def test_duplicate_decision_id_refused(tmp_path):
    pdir = storage.init_program(tmp_path, "p")
    e = {"entry_id": "DL-001", "timestamp": "t", "type": "other",
         "decided_by": {"name": "A", "role": "Program Owner"}, "decision": "d", "rationale": "r"}
    storage.append_decision(pdir, e)
    with pytest.raises(storage.DecisionIdConflict):
        storage.append_decision(pdir, e)
    assert len(storage.read_decisions(pdir)) == 1
    assert storage.next_entry_id(pdir) == "DL-002"


def test_next_id_never_reuses_a_number_after_a_gap(tmp_path):
    pdir = storage.init_program(tmp_path, "p")
    for eid in ("DL-001", "DL-005"):
        storage.append_decision(pdir, {"entry_id": eid, "timestamp": "t", "type": "other",
                                       "decided_by": {"name": "A", "role": "R"}, "decision": "d", "rationale": "r"})
    assert storage.next_entry_id(pdir) == "DL-006"


def test_one_change_at_a_time_per_program(approot, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server_mod, "PROGRAM_LOCK_WAIT_S", 0.2)
    app = server_mod.create_app(root=approot, transport=slow_echo(), api_key="k")
    c = TestClient(app)
    for pid in ("p1", "p2"):
        c.post("/api/programs", json={"program_id": pid})
    lock = app.state.program_locks.setdefault("p1", threading.Lock())
    lock.acquire()                                       # a long change is running on p1
    try:
        body = {"task_id": "render_prose", "model": "openai/gpt-6-sol"}
        busy = c.post("/api/programs/p1/policy/override", json=body)
        assert busy.status_code == 409 and "still running" in busy.json()["detail"]
        assert c.get("/api/programs/p1/policy").status_code == 200          # reads are not blocked
        assert c.post("/api/programs/p2/policy/override", json=body).status_code == 200   # other programs proceed
    finally:
        lock.release()
    assert c.post("/api/programs/p1/policy/override", json=body).status_code == 200
