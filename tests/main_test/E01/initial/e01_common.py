"""E01-only progression receipt and immutable experiment boundary."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "online"))
from online_common import (ROOT, LOCAL, PLAN, STATE, PROTOCOL, DESIGN, CONFIG, ONLINE_ROOT,
                           append, digest, dump, fingerprint, jsonl, now, rows, git_state, protected_snapshot)
from common import verify_local_policy, environment
CAL = ONLINE_ROOT / "ONLINE-CAL/ONLINE-CAL-recharged-20261124T160930987312Z"
N01 = ONLINE_ROOT / "N01/N01-compact-v4-20261124T162328385361Z"
REPAIR = LOCAL / "repairs/is1-source-v2-20261125"
ACCEPTANCE = HERE / "e01-user-authorization.json"
ARMS = ("E-F1", "E-A1")


def authorize():
    state = json.loads(STATE.read_text())
    assert state["current_experiment"] == "N01" and state["status"] == "awaiting_user_acceptance"
    assert state["run_id"] == N01.name and state["requires_user_acceptance_before_next"]
    assert json.loads((N01 / "verification.json").read_text())["status"] == "passed"
    assert json.loads((CAL / "results.json").read_text())["gate_passed"]
    record = {"at": now(), "user_statement": "先不做对比实验了，先做下一个实验吧",
              "authorized_experiment": "E01", "deferred": "IS1修复后的N01正式对比",
              "interpretation": "允许按原计划进入E01；不宣称N01方法质量达标，不以工程修复数据替代原N01结果。",
              "E08_authorized": False, "state_before": state,
              "original_n01_results_sha256": digest(N01 / "results.json"),
              "original_n01_verification_sha256": digest(N01 / "verification.json"),
              "repair_v2_manifest_sha256": digest(REPAIR / "runs/20261124T172612673702Z/manifest.json"),
              "formal_freeze_sha256": digest(CAL / "formal-freeze/freeze.json"),
              "production_checks_sha256": digest(ROOT / "src/finreader/audit/checks.py")}
    dump(ACCEPTANCE, record)
    state.update(current_experiment="E01", status="authorized", run_id=None, updated_at=record["at"],
                 authorization="用户跳过IS1修复后对比，明确授权下一项E01；E08仍须用户另行验收授权。")
    state["history"].extend([
        {"at": record["at"], "experiment": "N01", "status": "user_authorized_progression_with_limitations", "run_id": N01.name},
        {"at": record["at"], "experiment": "E01", "status": "authorized", "run_id": None}])
    # Do not retroactively turn progression into an unconditional N01 quality acceptance.
    dump(STATE, state, exclusive=False)


def require_current(statuses, run=None):
    state = json.loads(STATE.read_text())
    assert state["current_experiment"] == "E01" and state["status"] in statuses
    assert state["requires_user_acceptance_before_next"]
    assert run is None or state["run_id"] == run.name
    receipt = json.loads(ACCEPTANCE.read_text())
    assert receipt["authorized_experiment"] == "E01" and not receipt["E08_authorized"]
    return state


def transition(status, run):
    assert status in {"running", "needs_review", "awaiting_user_acceptance"}
    state = require_current({"authorized", "running", "needs_review"})
    state.update(status=status, run_id=run.name, updated_at=now())
    state["history"].append({"at": state["updated_at"], "experiment": "E01", "status": status, "run_id": run.name})
    dump(STATE, state, exclusive=False)


def verify_frozen(run):
    require_current({"running"}, run)
    m = json.loads((run / "manifest.started.json").read_text())
    assert digest(PLAN) == m["plan_sha256"]
    assert git_state() == m["git_before"] and protected_snapshot() == m["protected_files_before"]
    for key in ("code_sha256", "input_sha256", "prior_ledger_sha256"):
        for name, sha in m[key].items():
            assert digest(ROOT / name) == sha, name
    return m


if __name__ == "__main__":
    authorize()
