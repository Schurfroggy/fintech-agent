"""N01-only authorization, frozen inputs and source integrity."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "online"))
from online_common import (ROOT, LOCAL, PLAN, STATE, PROTOCOL, DESIGN, CONFIG, ONLINE_ROOT,
                           append, digest, dump, fingerprint, jsonl, now, rows, git_state, protected_snapshot)
from common import verify_local_policy, environment
CAL = ONLINE_ROOT / "ONLINE-CAL/ONLINE-CAL-recharged-20261124T160930987312Z"
ACCEPTANCE = HERE / "calibration-user-acceptance.json"
ARMS = ("N-E", "N-L", "N-H")


def accept_calibration():
    state = json.loads(STATE.read_text())
    assert state["current_experiment"] == "ONLINE-CAL" and state["status"] == "awaiting_user_acceptance"
    assert state["run_id"] == CAL.name and state["user_accepted_experiments"] == ["R00", "R01"]
    result = json.loads((CAL / "results.json").read_text())
    assert result["gate_passed"] and result["integrity_passed"] and result["model_calls"] == 10
    manifest = json.loads((CAL / "manifest.json").read_text())
    assert git_state() == manifest["git_before"] and protected_snapshot() == manifest["protected_files_before"]
    for key in ("code_sha256", "input_sha256"):
        for name, sha in manifest[key].items():
            assert digest(ROOT / name) == sha, name
    record = {"accepted_at": now(), "user_statement": "验收，继续实验", "accepted_experiment": "ONLINE-CAL",
              "accepted_run_id": CAL.name, "next_authorized_experiment": "N01", "E01_authorized": False,
              "results_sha256": digest(CAL / "results.json"), "verification_sha256": digest(CAL / "verification.json"),
              "formal_freeze_sha256": digest(CAL / "formal-freeze/freeze.json"), "state_before": state}
    dump(ACCEPTANCE, record)
    state.update(current_experiment="N01", status="authorized", run_id=None,
                 authorization="用户验收ONLINE-CAL并授权N01；E01及后续仍须逐项手动验收。",
                 user_accepted_experiments=["R00", "R01", "ONLINE-CAL"], updated_at=record["accepted_at"])
    state["history"].extend([
        {"at": record["accepted_at"], "experiment": "ONLINE-CAL", "status": "user_accepted", "run_id": CAL.name},
        {"at": record["accepted_at"], "experiment": "N01", "status": "authorized", "run_id": None}])
    dump(STATE, state, exclusive=False)
    print(json.dumps({"accepted": "ONLINE-CAL", "authorized": "N01", "E01_authorized": False}))


def require_current(statuses, run=None):
    state = json.loads(STATE.read_text())
    assert state["current_experiment"] == "N01" and state["status"] in statuses
    assert state["requires_user_acceptance_before_next"]
    assert state["user_accepted_experiments"] == ["R00", "R01", "ONLINE-CAL"]
    assert run is None or state["run_id"] == run.name
    return state


def transition(status, run):
    assert status in {"running", "needs_review", "awaiting_user_acceptance"}
    state = require_current({"authorized", "running", "needs_review"})
    state.update(status=status, run_id=run.name, updated_at=now())
    state["history"].append({"at": state["updated_at"], "experiment": "N01", "status": status, "run_id": run.name})
    dump(STATE, state, exclusive=False)


def verify_frozen(run):
    require_current({"running"}, run)
    m = json.loads((run / "manifest.started.json").read_text())
    assert digest(PLAN) == m["plan_sha256"]
    assert git_state() == m["git_before"] and protected_snapshot() == m["protected_files_before"]
    for key in ("code_sha256", "input_sha256"):
        for name, sha in m[key].items():
            assert digest(ROOT / name) == sha, name
    return m


if __name__ == "__main__":
    accept_calibration()
