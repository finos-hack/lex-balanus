"""Per-program model policy (spec/55 §4).

Which model runs each task is a *decision*, not a running toggle. Each program
carries a policy artifact: provisional (Recommended) by default, freely editable
while provisional, then **locked** by a ratification that writes a decision-log
entry. After locking it is read-only — "which model ran" becomes provenance, not
a live choice — and can only change by an explicit, logged re-open. The router
reads a program's ratified overrides at call time (as program-scoped overrides),
so the ledger's provenance flows from the policy that was decided.

Independence. Some tasks must run on a model from a different maker than the
task they check. A program may instead opt in to "a different model from the
same maker" (independence: different_model) — only where the install permits it
(models.yaml settings.independence.allow_same_maker), only while the policy is
provisional, and it takes effect only once the policy is locked, so it is always
part of a ratified, logged decision.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import presets as presets_mod


class PolicyError(Exception): ...
class PolicyLocked(PolicyError): ...

STRICT, RELAXED = "different_maker", "different_model"
INDEPENDENCE_MODES = (STRICT, RELAXED)


def policy_path(program_dir: str | Path) -> Path:
    return Path(program_dir) / "governed" / "model_policy.json"


def default_policy(program_id: str) -> dict:
    return {"program_id": program_id, "preset": "recommended", "lab": None,
            "overrides": {}, "independence": STRICT, "status": "provisional",
            "ratified_by": None, "ratified_at": None, "rationale": None, "hash": None}


def load(program_dir: str | Path, program_id: str) -> dict:
    p = policy_path(program_dir)
    if p.exists():
        return json.loads(p.read_text())
    return default_policy(program_id)


def save(program_dir: str | Path, doc: dict) -> dict:
    p = policy_path(program_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=2))
    return doc


def _guard_unlocked(doc: dict) -> None:
    if doc.get("status") == "ratified":
        raise PolicyLocked("Model policy is locked — re-open it before changing models")


def independence_of(doc: dict) -> str:
    return doc.get("independence") or STRICT


def set_preset(program_dir, program_id, registry, preset: str, lab=None) -> tuple[dict, list]:
    doc = load(program_dir, program_id)
    _guard_unlocked(doc)
    overrides, notes = presets_mod.resolve_preset(registry, preset, lab, independence=independence_of(doc))
    doc.update({"preset": preset, "lab": lab, "overrides": overrides})
    save(program_dir, doc)
    return doc, notes


def set_override(program_dir, program_id, task_id: str, model) -> dict:
    doc = load(program_dir, program_id)
    _guard_unlocked(doc)
    if model is None:
        doc["overrides"].pop(task_id, None)
    else:
        doc["overrides"][task_id] = model
    doc["preset"] = "custom"
    doc["lab"] = None
    save(program_dir, doc)
    return doc


def set_independence(program_dir, program_id, registry, mode: str) -> tuple[dict, list]:
    """Choose this program's independence rule (provisional only). Re-applies the
    current strategy so tasks the rule affects are re-assigned under it."""
    if mode not in INDEPENDENCE_MODES:
        raise PolicyError(f"independence must be one of {', '.join(INDEPENDENCE_MODES)}")
    doc = load(program_dir, program_id)
    _guard_unlocked(doc)
    if mode == RELAXED and not registry.settings.independence.allow_same_maker:
        raise PolicyError("This install does not permit same-maker independence. An administrator can "
                          "allow it in models.yaml (settings.independence) with a recorded reason.")
    doc["independence"] = mode
    notes: list = []
    if doc.get("preset") not in (None, "custom", "recommended"):
        doc["overrides"], notes = presets_mod.resolve_preset(registry, doc["preset"], doc.get("lab"),
                                                             independence=mode)
    save(program_dir, doc)
    return doc, notes


def effective_independence(doc: dict, settings) -> str:
    """The rule the router enforces for this program: the opt-in counts only in a
    LOCKED policy and only while the install still permits it — otherwise strict."""
    if (doc.get("status") == "ratified" and independence_of(doc) == RELAXED
            and settings.independence.allow_same_maker):
        return RELAXED
    return STRICT


def _hash(doc: dict) -> str:
    return "sha256:" + hashlib.sha256(
        json.dumps({"overrides": doc.get("overrides", {}), "pinned": doc.get("pinned_models") or {},
                    **({"independence": RELAXED} if independence_of(doc) == RELAXED else {})},
                   sort_keys=True).encode()).hexdigest()


def effective_overrides(doc: dict) -> dict:
    """What the router should use for this program. A ratified policy pins the exact
    model IDs it resolved to at lock time, so later changes to the app-wide defaults
    (models.yaml, presets) never silently change a locked program. Older policies
    locked before pinning existed carry no pins and keep following the defaults."""
    if doc.get("status") == "ratified" and doc.get("pinned_models"):
        return dict(doc["pinned_models"])
    return dict(doc.get("overrides") or {})


def ratify(program_dir, program_id, name: str, rationale: str,
           resolved_models: dict | None = None, settings=None) -> dict:
    doc = load(program_dir, program_id)
    if doc.get("status") == "ratified":
        raise PolicyError("Model policy is already locked")
    if independence_of(doc) == RELAXED and not (settings and settings.independence.allow_same_maker):
        raise PolicyError("This policy uses same-maker independence, which this install no longer permits. "
                          "Switch it back to different makers, or ask an administrator.")
    if resolved_models:
        doc["pinned_models"] = dict(sorted(resolved_models.items()))
    if independence_of(doc) == RELAXED:
        doc["independence_basis"] = settings.independence.reason
    doc["status"] = "ratified"
    doc["ratified_by"] = {"name": name, "role": "Program Owner"}
    doc["ratified_at"] = datetime.now(timezone.utc).isoformat()
    doc["rationale"] = rationale
    doc["hash"] = _hash(doc)
    save(program_dir, doc)
    return doc


def reopen(program_dir, program_id) -> dict:
    doc = load(program_dir, program_id)
    doc["status"] = "provisional"
    doc.pop("pinned_models", None)
    doc["ratified_by"] = None
    doc["ratified_at"] = None
    doc["hash"] = None
    save(program_dir, doc)
    return doc


INDEPENDENCE_NOTICE = (
    "Weaker independence check. In this program the independent checks (such as the "
    "effect classification of refactor proposals) were allowed to use a different model "
    "from the same maker, because this installation could reach only one maker\u2019s "
    "models. Models from one maker can share blind spots; weigh those checks accordingly.")


def independence_notice(doc: dict, used_in_stamps: bool = False) -> Optional[str]:
    """Text for exported documents when the same-maker opt-in applied to this program
    (ADR-022): its locked policy uses it, or any of its recorded checks ran under it."""
    if (doc.get("status") == "ratified" and independence_of(doc) == RELAXED) or used_in_stamps:
        basis = doc.get("independence_basis")
        return INDEPENDENCE_NOTICE + (f" Basis: {basis}." if basis else "")
    return None
