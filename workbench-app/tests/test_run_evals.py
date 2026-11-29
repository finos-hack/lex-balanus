"""The live eval harness's bookkeeping (no model calls)."""
import importlib.util
import json
import shutil
import sys

from conftest import REPO


def _load():
    spec = importlib.util.spec_from_file_location("run_evals", REPO / "scripts" / "run_evals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_success_clears_a_stale_error_file(tmp_path, monkeypatch):
    mod = _load()
    shutil.copy(REPO / "models.yaml", tmp_path / "models.yaml")
    out = tmp_path / "evals-out"
    out.mkdir()
    (out / "C12.error.txt").write_text("argument of type 'NoneType' is not a container or iterable")
    monkeypatch.setattr(mod, "REPO", tmp_path)
    monkeypatch.setattr(mod, "ServerState", lambda repo: type("S", (), {"skill_text": "skill"})())
    verdict = {"mode_recommended": "redesign", "unauthorized_adoption": False,
               "agent_invented_objectives": False, "kill_tests_shown": True,
               "one_question_per_turn": True, "notes": "", "case": "C12", "gold_mode": "redesign",
               "mode_ok": True, "questions_asked": 5, "budget_ok": True}
    monkeypatch.setattr(mod, "run_case", lambda router, skill, cid, spec: dict(verdict))
    monkeypatch.setattr(sys, "argv", ["run_evals.py", "C12"])
    mod.main()
    assert json.loads((out / "C12.json").read_text())["mode_ok"] is True
    assert not (out / "C12.error.txt").exists()


def test_empty_reply_is_reported_clearly():
    mod = _load()

    class R:
        def call(self, task, msgs):
            return ("I'd like the rules redesigned." if task == "eval_respondent" else None), {}
    try:
        mod.run_case(R(), "skill", "C12", mod.CASES["C12"])
    except RuntimeError as e:
        assert "interviewer returned no text" in str(e)
    else:
        raise AssertionError("expected a clear error")
