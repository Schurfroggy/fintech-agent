"""R01 authorization and integrity helpers; never authorize a successor."""
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
CODE = HERE.parent
ROOT = CODE.parents[1]
LOCAL = ROOT / "local-experiments"
sys.path.insert(0, str(CODE))
from common import STATE, digest, dump, git_state, now, protected_snapshot

REPAIR = LOCAL / "repairs/r00-cashflow-20261124T144725Z"
R00 = LOCAL / "runs/compact-v4/R00/R00-compact-v4-20261124T142813634120Z"
ACCEPTANCE = HERE / "r00-user-acceptance.json"


def accept_r00():
    state = json.loads(STATE.read_text())
    if state["current_experiment"] == "R01" and ACCEPTANCE.exists():
        assert "R00" in state["user_accepted_experiments"]
        return json.loads(ACCEPTANCE.read_text())
    assert state["current_experiment"] == "R00" and state["status"] == "awaiting_user_acceptance"
    assert not state["user_accepted_experiments"]
    repair = json.loads((REPAIR / "repair.finished.json").read_text())
    assert repair["unit_tests"]["passed"] == 105
    assert all(digest(ROOT / path) == sha for path, sha in repair["source_sha256"].items())
    regression = ROOT / repair["regression_path"]
    assert json.loads((regression / "results.json").read_text())["integrity_passed"]
    accepted = {"accepted_at": now(), "user_statement": "好的，验收通过，开始下一个实验",
                "accepted_experiment": "R00", "accepted_run_id": R00.name,
                "accepted_scoring_revision": "R00-scoring-v2", "accepted_repair_path": str(REPAIR.relative_to(ROOT)),
                "accepted_repair_regression": repair["regression_path"],
                "accepted_source_sha256": repair["source_sha256"],
                "repair_record_sha256": digest(REPAIR / "repair.finished.json"),
                "regression_results_sha256": digest(regression / "results.json"),
                "state_before": state, "next_authorized_experiment": "R01",
                "successor_after_R01_authorized": False,
                "rule": "Only explicit user acceptance can authorize the next experiment; technical completion cannot."}
    dump(ACCEPTANCE, accepted)
    state.update(current_experiment="R01", status="authorized", run_id=None,
                 authorization="用户明确验收R00及本地修复回归，并授权顺序中的下一项R01；R01后仍须手动验收。",
                 user_accepted_experiments=["R00"], updated_at=now())
    state["history"].append({"at": state["updated_at"], "experiment": "R00", "status": "user_accepted",
                             "run_id": R00.name, "acceptance_path": str(ACCEPTANCE.relative_to(ROOT))})
    state["history"].append({"at": state["updated_at"], "experiment": "R01", "status": "authorized", "run_id": None})
    dump(STATE, state, exclusive=False)
    return accepted


def verify_accepted_sources():
    accepted = json.loads(ACCEPTANCE.read_text())
    for path, sha in accepted["accepted_source_sha256"].items():
        if digest(ROOT / path) != sha:
            raise RuntimeError("Accepted repair source changed: " + path)
    before = json.loads((R00 / "manifest.json").read_text())["protected_files_before"]
    current = protected_snapshot()
    changed = {path for path, sha in before.items() if current[path] != sha}
    if changed != set(accepted["accepted_source_sha256"]):
        raise RuntimeError("Unexpected baseline changes: " + str(sorted(changed)))
    return accepted


def require_current(statuses, run_id=None):
    state = json.loads(STATE.read_text())
    if (state["current_experiment"] != "R01" or state["status"] not in statuses
            or "R00" not in state["user_accepted_experiments"] or "R01" in state["user_accepted_experiments"]
            or not state["requires_user_acceptance_before_next"]
            or (run_id is not None and state["run_id"] != run_id)):
        raise RuntimeError("R01 is not authorized in the current manual-acceptance state")
    return state


def transition(status, run_id):
    if status not in {"running", "needs_review", "awaiting_user_acceptance"}:
        raise ValueError("R01 runner cannot approve itself or authorize its successor")
    state = require_current({"authorized", "running", "needs_review"}, None)
    state.update(status=status, run_id=run_id, updated_at=now())
    state["history"].append({"at": state["updated_at"], "experiment": "R01", "status": status, "run_id": run_id})
    dump(STATE, state, exclusive=False)


def method_code_hashes():
    paths = set(CODE.glob("*.py")) | set(HERE.glob("*.py"))
    upstream = LOCAL / "datasets/upstream/67b5b4609fab507d27fb736978f61e7cfca6d9c4"
    paths.update(upstream.rglob("*.py"))
    paths.update((upstream / "schemas").glob("*.xlsx"))
    return {str(path.relative_to(ROOT)): digest(path) for path in sorted(paths)}


if __name__ == "__main__":
    accepted = accept_r00()
    print(json.dumps({"accepted": "R00", "authorized": "R01", "source_sha256": accepted["accepted_source_sha256"]}, ensure_ascii=False))
