"""Run the frozen 60-case N01 only, without changing any accepted method."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import shutil
import sys
import time

from n01_common import *
import n01_methods as methods
import n01_transport as transport
from pilot_account import credential


def prepare():
    require_current({"authorized"})
    assert sys.executable == str(ROOT / ".venv/bin/python")
    before = verify_local_policy()
    accepted = json.loads(ACCEPTANCE.read_text())
    assert digest(CAL / "formal-freeze/freeze.json") == accepted["formal_freeze_sha256"]
    freeze = json.loads((CAL / "formal-freeze/freeze.json").read_text())
    for p, sha in freeze["files_sha256"].items():
        assert digest(ROOT / p) == sha
    source = CAL / "formal-freeze/N01"
    cases, refs = rows(source / "cases.jsonl"), rows(source / "reference.jsonl")
    assert len(cases) == 60 and Counter(c["batch"] for c in cases) == {1: 20, 2: 20, 3: 20}
    assert Counter(r["stratum"] for r in refs) == {"clean": 30, "AE": 6, "CL": 12, "YOY": 9, "MR": 3}
    assert len({r["issuer_id"] for r in refs if not r["has_error"]}) == 30
    run = ONLINE_ROOT / "N01" / ("N01-compact-v4-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    run.mkdir(parents=True)
    for folder in ("initial_inputs", "raw", "reference"):
        (run / folder).mkdir()
    shutil.copyfile(source / "cases.jsonl", run / "cases.jsonl")
    shutil.copyfile(source / "reference.jsonl", run / "reference/facts.jsonl")
    shutil.copyfile(source / "sampling.json", run / "reference/sampling.json")
    jsonl(run / "requests.jsonl", [])
    jsonl(run / "predictions.jsonl", [])
    rng = random.Random(42)
    order, profiles = {}, []
    for c in cases:
        visible = json.loads((ROOT / c["visible_path"]).read_text())
        assert digest(ROOT / c["visible_path"]) == c["visible_sha256"]
        rule = methods.rule_arm(visible)
        pair = ["N-L", "N-H"]
        rng.shuffle(pair)
        order[c["case_id"]] = ["N-E", *pair]
        for arm in pair:
            messages = methods.messages(visible, arm, rule if arm == "N-H" else None)
            count = transport.legacy.count_prompt(messages)
            path = run / "initial_inputs" / (c["case_id"] + "__" + arm + ".json")
            dump(path, {"messages": messages, "counted_prompt_tokens": count, "messages_sha256": fingerprint(messages)})
            profiles.append({"case_id": c["case_id"], "arm_id": arm, "count": count,
                             "fits": count+64 <= transport.LIMITS[arm][0]})
    cal_manifest = json.loads((CAL / "manifest.started.json").read_text())
    code = dict(cal_manifest["code_sha256"])
    code.update({str(p.relative_to(ROOT)): digest(p) for p in HERE.glob("*.py")})
    inputs = {str(p.relative_to(ROOT)): digest(p) for folder in ("initial_inputs", "reference") for p in (run / folder).rglob("*") if p.is_file()}
    inputs.update({c["visible_path"]: c["visible_sha256"] for c in cases})
    inputs.update(freeze["N01"]["source_sha256"])
    for p in (ACCEPTANCE, run / "cases.jsonl", CAL / "results.json", source / "cases.jsonl", source / "reference.jsonl"):
        inputs[str(p.relative_to(ROOT))] = digest(p)
    prior = transport.history()
    assert len(prior) == 11 and sum(e["event_type"] == "settled" for e in prior) == 10
    assert sum(e["usage"]["total_tokens"] for e in prior if e["event_type"] == "settled") == 14558
    dump(run / "manifest.started.json", {
        "protocol_version": PROTOCOL, "experiment_id": "N01", "run_id": run.name, "started_at": now(),
        "plan_sha256": digest(PLAN), "code_sha256": code, "input_sha256": inputs,
        "git_before": before, "protected_files_before": protected_snapshot(), "environment": environment(),
        "python_executable": sys.executable, "model": CONFIG["model"], "accepted_calibration": CAL.name,
        "dataset": "FinVerBench authors rounded visible diagnostic subset", "planned_cases": 60, "planned_condition_runs": 180,
        "companies": len({c["issuer_id"] for c in cases}), "max_model_calls": 120, "max_tokens": 507600,
        "calibration_predictions_reused": False, "sample_manifest_reused": True,
        "frozen_case_manifest_sha256": digest(source / "cases.jsonl"), "execution_order": order,
        "batches": {str(b): [c["case_id"] for c in cases if c["batch"] == b] for b in (1, 2, 3)},
        "prompt_profiles": profiles, "initial_overflow_conditions": sum(not p["fits"] for p in profiles),
        "scoring": CONFIG["scoring"]["audit"], "statistics": CONFIG["statistics"],
        "historical_budget": {"compact_settled_tokens": 14558, "compact_unknown_reserved_tokens": 4480,
                              "older_pilot_settled_tokens": 69082, "older_pilot_unknown_reserved_tokens": 6884},
        "prior_ledger_sha256": {str(p.relative_to(ROOT)): digest(p) for p in ONLINE_ROOT.glob("*/*/requests.jsonl") if p != run / "requests.jsonl"},
        "method_disclosure": "Identical N-E/N-L/N-H rule, prompt, normalization, model and per-request caps as accepted calibration; new N01 gate/budget and case-level scorer only",
        "manual_acceptance": "pending", "next_experiment_authorized": False})
    transition("running", run)
    print(str(run), flush=True)


def measure(run, case, arm, api_key, stopped=None):
    key = {"protocol_version": PROTOCOL, "experiment_id": "N01", "run_id": run.name, "case_id": case["case_id"],
           "issuer_id": case["issuer_id"], "arm_id": arm, "attempt": 1}
    pred = {**key, "batch": case["batch"], "input_sha256": case["visible_sha256"], "status": "not_run", "error_code": None,
            "result": None, "evidence": [], "raw_output_path": None, "model_calls": 0, "tokens": 0, "unknown_reserved_tokens": 0}
    visible = json.loads((ROOT / case["visible_path"]).read_text())
    started = time.monotonic()
    stop = None
    raw = run / "raw" / case["case_id"] / arm
    raw.mkdir(parents=True)
    try:
        if arm == "N-E":
            result = methods.rule_arm(visible)
            dump(raw / "rule-output.json", result)
            pred.update(status="completed", result=result["result"], raw_output_path=str((raw / "rule-output.json").relative_to(run)))
        elif stopped:
            pred.update(status="not_run", error_code="queue_stopped:" + stopped)
        else:
            rule = json.loads((run / "raw" / case["case_id"] / "N-E/rule-output.json").read_text())
            prepared = json.loads((run / "initial_inputs" / (case["case_id"] + "__" + arm + ".json")).read_text())
            messages = methods.messages(visible, arm, rule if arm == "N-H" else None)
            assert messages == prepared["messages"] and fingerprint(messages) == prepared["messages_sha256"]
            response = transport.invoke(run, key, messages, api_key, deadline=started+420)
            result = methods.normalize_response(response["choices"][0]["message"]["content"], visible)
            pred.update(status="completed", result=result)
    except transport.BudgetStop as exc:
        pred.update(status="budget_blocked", error_code=exc.code)
        if exc.code != "input_limit":
            stop = exc.code
    except transport.ServiceStop as exc:
        pred.update(status="timeout" if "timeout" in exc.code.lower() else "failed" if exc.sent else "not_run", error_code=exc.code)
        stop = exc.code
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        pred.update(status="invalid_output", error_code="output_contract", parse_detail=str(exc)[:200])
    response_path = run / "online_raw" / case["case_id"] / arm / "step-1/response.json"
    if response_path.exists():
        pred["raw_output_path"] = str(response_path.relative_to(run))
    own = [e for e in transport.history() if e["run_id"] == run.name and e["case_id"] == case["case_id"] and e["arm_id"] == arm]
    pred.update(model_calls=len(own), tokens=sum(e["usage"]["total_tokens"] for e in own if e["event_type"] == "settled"),
                unknown_reserved_tokens=sum(e["reservation"]["total_tokens"] for e in own if e["event_type"] != "settled"),
                elapsed_ms=round((time.monotonic()-started)*1000))
    if pred["result"]:
        pred["evidence"] = pred["result"]["evidence_ids"]
    append(run / "predictions.jsonl", pred)
    print(f'batch{case["batch"]}', case["case_id"], arm, pred["status"], pred["error_code"], flush=True)
    return stop


def execute(run):
    manifest = verify_frozen(run)
    assert not rows(run / "predictions.jsonl") and not rows(run / "requests.jsonl"), "No automatic rerun"
    api_key = credential()
    stop, availability = None, None
    try:
        availability = transport.legacy.check_model(api_key)
    except transport.ServiceStop as exc:
        stop = exc.code
    dump(run / "account-preflight.json", {"at": now(), "model_registry": availability, "stop_reason": stop})
    for batch in (1, 2, 3):
        for case in [c for c in rows(run / "cases.jsonl") if c["batch"] == batch]:
            verify_frozen(run)
            for arm in manifest["execution_order"][case["case_id"]]:
                failure = measure(run, case, arm, api_key, stop)
                stop = stop or failure
        pp = [p for p in rows(run / "predictions.jsonl") if p["batch"] == batch]
        assert len(pp) == 60
        dump(run / f"batch{batch:02}.json", {"completed_at": now(), "batch": batch, "condition_records": len(pp),
              "status_counts": dict(Counter(p["status"] for p in pp)), "model_calls": sum(p["model_calls"] for p in pp),
              "settled_tokens": sum(p["tokens"] for p in pp), "stop_reason": stop, "next_experiment_authorized": False})
        print(f"Batch {batch}/3 recorded; no successor authorized", flush=True)
    dump(run / "execution.finished.json", {"ended_at": now(), "stop_reason": stop, "next_experiment_authorized": False})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "run"))
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare()
    else:
        assert args.run_dir
        execute(args.run_dir.resolve())
