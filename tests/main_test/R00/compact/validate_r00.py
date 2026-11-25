"""Independent count/artifact/isolation audit; never approves the next experiment."""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

from common import CODE, ROOT, STATE, digest, dump, git_state, now, protected_snapshot, rows, transition


def validate(run):
    manifest = json.loads((run / "manifest.json").read_text())
    cases, predictions = rows(run / "cases.jsonl"), rows(run / "predictions.jsonl")
    refs = rows(run / "freeze/reference/facts.jsonl")
    check_results = []

    def check(name, passed, detail=None):
        check_results.append({"name": name, "passed": bool(passed), "detail": detail})

    check("10 development companies", len(cases) == len({c["issuer_id"] for c in cases}) == 10 and all(c["split"] == "dev" for c in cases))
    expected = {(c["case_id"], arm) for c in cases for arm in ("R-U", "R-V", "R-P")}
    keys = [(p["case_id"], p["arm_id"]) for p in predictions]
    check("all 30 first-attempt states", len(keys) == 30 and set(keys) == expected and len(set(keys)) == 30 and all(p["attempt"] == 1 for p in predictions))
    check("zero model budget", (run / "requests.jsonl").stat().st_size == 0 and all(p["model_calls"] == p["tokens"] == 0 for p in predictions))
    by_ref = defaultdict(list)
    for r in refs:
        if r.get("applicable", True):
            by_ref[r["case_id"]].append(r)
    independent = {}
    grouped = defaultdict(dict)
    for pred in predictions:
        cid, arm = pred["case_id"], pred["arm_id"]
        grouped[cid][arm] = pred
        reference = by_ref[cid]
        applicable = {(r["statement"], r["concept"]): r for r in reference}
        candidates = [f for f in pred["result"] if (f.get("statement"), f.get("concept")) in applicable and f.get("value") is not None and str(f.get("value")).strip()]
        correct_slots = set()
        for f in candidates:
            slot = (f["statement"], f["concept"])
            r = applicable[slot]
            try:
                amount_ok = Decimal(str(f["value"])).is_finite() and Decimal(str(f["value"])) == Decimal(str(r["value_base"]))
            except (InvalidOperation, ValueError):
                amount_ok = False
            if amount_ok and all(f.get(k) == r.get(k) for k in ("period", "currency", "scope", "unit")):
                correct_slots.add(slot)
        independent[cid, arm] = (len(correct_slots), len(candidates), len(reference))
        check(cid + ":" + arm + ":public input", pred["input_sha256"] == next(c["pdf_sha256"] for c in cases if c["case_id"] == cid))
        check(cid + ":" + arm + ":outer guard", pred.get("guard_events") == [])
        if pred.get("raw_output_path"):
            raw_path = run / pred["raw_output_path"]
            raw = json.loads(raw_path.read_text())
            check(cid + ":" + arm + ":native fields", raw["fields"] == pred["result"] and raw["status"] == pred["status"])
            if pred.get("workbook_path"):
                check(cid + ":" + arm + ":workbook digest", digest(run / pred["workbook_path"]) == pred["workbook_sha256"])
            child_guard = raw_path.parent / "extractor_guard.json"
            if arm in {"R-U", "R-V"} and pred["status"] in {"completed", "partial"}:
                check(cid + ":" + arm + ":extractor guard", child_guard.exists() and json.loads(child_guard.read_text())["events"] == [])
            if arm == "R-P" and pred.get("reader_path"):
                from finreader.export.json_export import validate_file
                native = run / pred["reader_path"]
                check(cid + ":R-P:reader schema", not validate_file(native, ROOT / "schemas/reader_output.schema.json"))
                parsed = json.loads(native.read_text())
                check(cid + ":R-P:native usage", all(parsed["llm_usage"].get(k, 0) == 0 for k in ("calls", "prompt_tokens", "completion_tokens")))
    for cid, arms in grouped.items():
        check(cid + ":R-V/R-P byte pairing", arms["R-V"]["workbook_sha256"] is not None and arms["R-V"]["workbook_sha256"] == arms["R-P"]["workbook_sha256"])
    scored = rows(run / "case_results.jsonl")
    check("scorer coverage", {(s["case_id"], s["arm_id"]) for s in scored} == expected)
    for s in scored:
        key = s["case_id"], s["arm_id"]
        check("independent C/O/G:" + ":".join(key), independent[key] == (s["C"], s["O"], s["G"]))
    result = json.loads((run / "results.json").read_text())
    for a in result["overall"]:
        own = [v for (cid, arm), v in independent.items() if arm == a["arm_id"]]
        C, O, G = (sum(t[i] for t in own) for i in range(3))
        check(a["arm_id"] + ":summary counts", (C, O, G) == (a["C"], a["O"], a["G"]))
        check(a["arm_id"] + ":Precision/Recall", a["precision"] == (C / O if O else None) and a["recall"] == C / G)
    with (run / "summary.csv").open(encoding="utf-8-sig") as f:
        summary = list(csv.DictReader(f))
    check("six displayed metric rows", len(summary) == 6)
    for row in summary:
        own = [v for (cid, arm), v in independent.items() if arm == row["arm_id"]]
        denominator = sum(t[1 if row["metric_id"] == "read_precision" else 2] for t in own)
        check(row["arm_id"] + ":" + row["metric_id"] + ":csv", int(row["numerator"]) == sum(t[0] for t in own) and int(row["denominator"]) == denominator)
    registry = json.loads((run / "freeze/freeze.json").read_text())
    check("frozen inputs intact", all(digest(ROOT / p) == sha for p, sha in registry["files_sha256"].items()))
    check("frozen code intact", all(digest(ROOT / p) == sha for p, sha in manifest["code_sha256"].items()))
    check("protected files unchanged", protected_snapshot() == manifest["protected_files_before"])
    check("Git state unchanged", git_state() == manifest["git_before"])
    check("R01 has not started", not (run.parents[1] / "R01").exists())
    state = json.loads(STATE.read_text())
    check("user acceptance gate active", state["requires_user_acceptance_before_next"] and state["current_experiment"] == "R00" and not state["user_accepted_experiments"])
    passed = all(c["passed"] for c in check_results)
    verification = {"status": "passed" if passed else "failed", "validated_at": now(), "run_id": run.name,
                    "checks_passed": sum(c["passed"] for c in check_results), "checks_failed": sum(not c["passed"] for c in check_results),
                    "checks": check_results, "validator_sha256": digest(__file__), "predictions_sha256": digest(run / "predictions.jsonl"),
                    "manual_acceptance": "pending", "next_experiment_authorized": False,
                    "interpretation": "Technical integrity validation only. The user must accept R00 before R01 may start."}
    dump(run / "verification.json", verification)
    transition("R00", "awaiting_user_acceptance" if passed else "needs_review", run.name)
    print(json.dumps({k: verification[k] for k in ("status", "checks_passed", "checks_failed", "manual_acceptance")}, ensure_ascii=False))
    if not passed:
        print(json.dumps([c for c in check_results if not c["passed"]], ensure_ascii=False))
        raise SystemExit(1)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    validate(parser.parse_args().run_dir.resolve())
