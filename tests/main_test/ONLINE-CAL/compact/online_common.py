"""Shared local-only paths, immutable output helpers and acceptance gates."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common import ROOT, LOCAL, PLAN, STATE, PROTOCOL, digest, dump, rows, jsonl, now, git_state, protected_snapshot
sys.path.insert(0, str(LOCAL / "src"))
DESIGN = json.loads(PLAN.read_text())
CONFIG = DESIGN["common_protocol"]
ONLINE_ROOT = LOCAL / "runs/compact-v4"


def require_current(statuses, run=None):
    state = json.loads(STATE.read_text())
    if (state["current_experiment"] != "ONLINE-CAL" or state["status"] not in statuses
            or not state["requires_user_acceptance_before_next"]
            or state["user_accepted_experiments"] != ["R00", "R01"]
            or (run is not None and state["run_id"] != run.name)):
        raise RuntimeError("ONLINE-CAL not authorized; successors require separate acceptance")
    return state


def transition(status, run):
    assert status in {"running", "needs_review", "awaiting_user_acceptance"}
    state = require_current({"authorized", "running", "needs_review"})
    state.update(status=status, run_id=run.name, updated_at=now())
    state["history"].append({"at": state["updated_at"], "experiment": "ONLINE-CAL", "status": status, "run_id": run.name})
    dump(STATE, state, exclusive=False)


def append(path, value):
    import os
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def fingerprint(obj):
    import hashlib
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def frozen_hashes():
    # Include the read-only reused pilot modules as well as new method code.
    paths = set(HERE.glob("*.py")) | set((LOCAL / "src").glob("*.py"))
    return {str(p.relative_to(ROOT)): digest(p) for p in sorted(paths)}


def verify_frozen(run):
    require_current({"running"}, run)
    m = json.loads((run / "manifest.started.json").read_text())
    assert digest(PLAN) == m["plan_sha256"]
    assert git_state() == m["git_before"]
    assert protected_snapshot() == m["protected_files_before"]
    for key in ("code_sha256", "input_sha256"):
        for path, sha in m[key].items():
            assert digest(ROOT / path) == sha, path
    return m
