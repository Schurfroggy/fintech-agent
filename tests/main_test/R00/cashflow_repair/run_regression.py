"""Offline repair regression on the already frozen R00 development cases.

Keeps the original R00 run and acceptance gate unchanged. Reuses its isolated
worker boundary, but records the explicitly authorized local source changes.
"""
from pathlib import Path
from datetime import datetime, timezone
import json
import sys

REPAIR = Path(__file__).resolve().parent
ROOT = REPAIR.parents[2]
CODE = ROOT / "local-experiments/compact-v4"
sys.path.insert(0, str(CODE))
from common import STATE, digest, dump, git_state, jsonl, now, protected_snapshot, rows
from run_r00 import execute, write_csv
from r00_scoring_v2 import aggregate_cases, score_predictions

BASE = ROOT / "local-experiments/runs/compact-v4/R00/R00-compact-v4-20261124T142813634120Z"


def main():
    authorized = json.loads((REPAIR / "repair.started.json").read_text())
    gate = STATE.read_bytes()
    state = json.loads(gate)
    assert state["current_experiment"] == "R00" and state["status"] == "awaiting_user_acceptance"
    assert not state["user_accepted_experiments"]
    original_manifest = json.loads((BASE / "manifest.json").read_text())
    original_files = {str(p.relative_to(ROOT)): digest(p) for p in BASE.rglob("*") if p.is_file()}
    frozen_code = original_manifest["code_sha256"]
    assert all(digest(ROOT / p) == sha for p, sha in frozen_code.items())
    protected = protected_snapshot()
    modified = {p for p, sha in original_manifest["protected_files_before"].items() if protected[p] != sha}
    assert modified <= set(authorized["authorized_scope"]), modified
    assert modified, "No source repair exists"
    current_sources = {p: digest(ROOT / p) for p in authorized["authorized_scope"]}
    cases = rows(BASE / "cases.jsonl")
    references = rows(BASE / "freeze/reference/facts.jsonl")
    assert len(cases) == 10 and all(c["split"] == "dev" for c in cases)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run = REPAIR / ("regression-" + stamp)
    (run / "inputs").mkdir(parents=True)
    (run / "raw").mkdir()
    for case in cases:
        dump(run / "inputs" / (case["case_id"] + ".json"), {**case, "run_id": run.name})
    jsonl(run / "cases.jsonl", cases)
    jsonl(run / "requests.jsonl", [])
    start = {"role": "authorized_local_repair_regression", "run_id": run.name, "started_at": now(),
             "original_run": str(BASE.relative_to(ROOT)), "source_sha256": current_sources,
             "frozen_worker_code_sha256": frozen_code, "regression_code_sha256": digest(__file__),
             "scorer_sha256": digest(CODE / "r00_scoring_v2.py"), "original_artifacts_sha256": original_files,
             "gate_sha256": digest(STATE), "git_before": git_state(), "model_calls": 0, "tokens": 0,
             "cases": 10, "stages": "Vendor workbook generation then native Reader; compare repaired R-P with original R-P.",
             "evaluation_scope": "same frozen dev references; no held-out test opened; no new experiment authorized"}
    dump(run / "manifest.started.json", start)
    print(str(run), flush=True)
    predictions, commands = [], []
    for case in cases:
        for arm in ("R-V", "R-P"):
            pred, cmd = execute(run, case, arm, predictions)
            predictions.append(pred)
            commands.append(cmd)
            with (run / "predictions.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(pred, ensure_ascii=False, allow_nan=False) + "\n")
            print(case["issuer_id"], arm, pred["status"], pred["error_code"], flush=True)
    jsonl(run / "commands.jsonl", commands)
    reader_predictions = [p for p in predictions if p["arm_id"] == "R-P"]
    scored = score_predictions(references, reader_predictions, expected_arms=("R-P",))
    summary = aggregate_cases(scored, bootstrap_reps=0)
    old = [r for r in rows(BASE / "reanalysis-v2/case_results.jsonl") if r["arm_id"] == "R-P"]
    old_summary = aggregate_cases(old, bootstrap_reps=0)
    jsonl(run / "case_results.jsonl", scored)
    write_csv(run / "case_results.csv", [{**r, "status": r["execution_status"]} for r in scored],
              ["case_id", "issuer_id", "arm_id", "status", "C", "O", "G", "precision", "recall"])
    write_csv(run / "by_statement.csv", summary["by_statement"],
              ["arm_id", "statement", "C", "O", "G", "precision", "recall", "n_cases"])
    comparisons = []
    for before, after in zip(sorted(old, key=lambda r: r["case_id"]), sorted(scored, key=lambda r: r["case_id"])):
        assert before["case_id"] == after["case_id"]
        for b, a in zip(before["target_scores"], after["target_scores"]):
            assert b["target_id"] == a["target_id"]
            if (b["C"], b["O"]) != (a["C"], a["O"]):
                comparisons.append({"case_id": before["case_id"], "target_id": b["target_id"],
                                    "old_C": b["C"], "new_C": a["C"], "old_O": b["O"], "new_O": a["O"],
                                    "old_reasons": b["reason_codes"], "new_reasons": a["reason_codes"]})
    jsonl(run / "changed_targets.jsonl", comparisons)
    checks = {
        "all_20_stages_completed": len(predictions) == 20 and all(p["status"] == "completed" for p in predictions),
        "no_guard_events": all(p["guard_events"] == [] for p in predictions),
        "no_model_calls": all(p["model_calls"] == p["tokens"] == 0 for p in predictions),
        "source_unchanged_during_regression": all(digest(ROOT / p) == sha for p, sha in current_sources.items()),
        "original_artifacts_preserved": all(digest(ROOT / p) == sha for p, sha in original_files.items()),
        "frozen_worker_code_preserved": all(digest(ROOT / p) == sha for p, sha in frozen_code.items()),
        "manual_gate_unchanged": STATE.read_bytes() == gate,
        "R01_not_started": not (BASE.parents[1] / "R01").exists(),
        "no_page_range_overflow": all("out of range" not in (run / "raw" / c["case_id"] / "R-V/extractor.stdout.log").read_text() for c in cases),
    }
    for case in cases:
        cid = case["case_id"]
        vendor = next(p for p in predictions if p["case_id"] == cid and p["arm_id"] == "R-V")
        reader = next(p for p in predictions if p["case_id"] == cid and p["arm_id"] == "R-P")
        checks[cid + ":paired_workbook"] = vendor["workbook_sha256"] is not None and vendor["workbook_sha256"] == reader["workbook_sha256"]
        child = run / "raw" / cid / "R-V/extractor_guard.json"
        checks[cid + ":extractor_guard"] = child.exists() and json.loads(child.read_text())["events"] == []
    result = {"run_id": run.name, "role": "development_repair_regression", "before": old_summary, "after": summary,
              "checks": checks, "integrity_passed": all(checks.values()), "new_model_calls": 0, "new_tokens": 0,
              "manual_acceptance": "pending", "next_experiment_started": False}
    dump(run / "results.json", result)
    dump(run / "manifest.json", {**start, "ended_at": now(), "git_after": git_state(),
                                 "outputs_sha256": {p.name: digest(p) for p in run.iterdir() if p.is_file()}})
    print(json.dumps({"run": str(run), "checks": checks, "before": old_summary["overall"], "after": summary["overall"],
                      "by_statement": summary["by_statement"]}, ensure_ascii=False), flush=True)
    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
