"""Execute only the preselected E01 cases, using unchanged calibrated methods."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import shutil
import sys
import time

from e01_common import *
import methods
import e01_transport as transport
from pilot_account import credential


def prepare():
    require_current({"authorized"})
    assert sys.executable == str(ROOT / ".venv/bin/python")
    before = verify_local_policy()
    accepted = json.loads(ACCEPTANCE.read_text())
    assert digest(CAL / "formal-freeze/freeze.json") == accepted["formal_freeze_sha256"]
    frozen = json.loads((CAL / "formal-freeze/freeze.json").read_text())
    for p, sha in frozen["files_sha256"].items():
        assert digest(ROOT / p) == sha, p
    cal_manifest = json.loads((CAL / "manifest.started.json").read_text())
    for p, sha in cal_manifest["code_sha256"].items():
        assert digest(ROOT / p) == sha, p
    source = CAL / "formal-freeze/E01"
    cases, refs = rows(source / "cases.jsonl"), rows(source / "reference.jsonl")
    assert len(cases) == len({c["issuer_id"] for c in cases}) == 120
    assert Counter(c["batch"] for c in cases) == {1: 40, 2: 40, 3: 40}
    reference = {r["case_id"]: r for r in refs}
    for batch in (1, 2, 3):
        assert Counter(reference[c["case_id"]]["stratum"] for c in cases if c["batch"] == batch) == {
            "ie_false": 10, "ie_true": 10, "numeric_false": 10, "numeric_true": 10}
    excluded = json.loads((source / "sampling.json").read_text())["excluded_development_ciks"]
    assert not set(excluded) & {c["issuer_id"] for c in cases}
    run = ONLINE_ROOT / "E01" / ("E01-compact-v4-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    run.mkdir(parents=True)
    for folder in ("initial_inputs", "raw", "reference"):
        (run / folder).mkdir()
    shutil.copyfile(source / "cases.jsonl", run / "cases.jsonl")
    for name in ("reference.jsonl", "sampling.json", "E08-preselected.jsonl"):
        shutil.copyfile(source / name, run / "reference" / name)
    jsonl(run / "requests.jsonl", [])
    jsonl(run / "predictions.jsonl", [])
    rng, order, profiles = random.Random(42), {}, []
    for c in cases:
        visible = json.loads((ROOT / c["visible_path"]).read_text())
        assert digest(ROOT / c["visible_path"]) == c["visible_sha256"]
        assert set(visible) == {"claim", "report", "source_url", "documents"}
        pair = list(ARMS)
        rng.shuffle(pair)
        order[c["case_id"]] = pair
        for arm in ARMS:
            messages, catalogue = methods.initial(visible, arm, c["kind"])
            count = transport.legacy.count_prompt(messages)
            dest = run / "initial_inputs" / (c["case_id"]+"__"+arm+".json")
            dump(dest, {"messages": messages, "catalogue": catalogue, "counted_prompt_tokens": count,
                        "messages_sha256": fingerprint(messages)})
            profiles.append({"case_id": c["case_id"], "arm_id": arm, "count": count,
                             "fits": count+64 <= transport.LIMITS[arm][0]})
    code = dict(cal_manifest["code_sha256"])
    paths = list(HERE.glob("*.py")) + [HERE.parent / "common.py", HERE.parent / "n01/n01_statistics.py",
                                     HERE.parent / "recharge/resume_policy.py"]
    code.update({str(p.relative_to(ROOT)): digest(p) for p in paths})
    inputs = {str(p.relative_to(ROOT)): digest(p) for folder in ("initial_inputs", "reference")
              for p in (run / folder).rglob("*") if p.is_file()}
    inputs.update({c["visible_path"]: c["visible_sha256"] for c in cases})
    inputs.update(frozen["E01"]["source_sha256"])
    for p in (ACCEPTANCE, run / "cases.jsonl", CAL / "results.json", source / "cases.jsonl", source / "reference.jsonl"):
        inputs[str(p.relative_to(ROOT))] = digest(p)
    historical = {str(p.relative_to(ROOT)): digest(p)
                  for folder in (LOCAL / "runs", LOCAL / "repairs", LOCAL / "diagnostics")
                  for p in folder.rglob("*")
                  if p.is_file() and not p.is_relative_to(run) and "test-deps" not in p.parts and "__pycache__" not in p.parts}
    dump(run / "historical-files-before.json", historical)
    inputs[str((run / "historical-files-before.json").relative_to(ROOT))] = digest(run / "historical-files-before.json")
    prior = transport.history()
    assert len(prior) == 131 and sum(e["event_type"] == "settled" for e in prior) == 130
    assert sum(e["usage"]["total_tokens"] for e in prior if e["event_type"] == "settled") == 179101
    dump(run / "manifest.started.json", {
        "protocol_version": PROTOCOL, "experiment_id": "E01", "run_id": run.name, "started_at": now(),
        "plan_sha256": digest(PLAN), "root_protocol_sha256": digest(ROOT / "实验测试规约.md"),
        "code_sha256": code, "input_sha256": inputs, "git_before": before,
        "protected_files_before": protected_snapshot(), "environment": environment(),
        "python_executable": sys.executable, "model": CONFIG["model"], "accepted_calibration": CAL.name,
        "dataset": "FinDVer test IE/numeric, all testmini companies excluded", "planned_cases": 120,
        "planned_condition_runs": 240, "companies": 120, "max_model_calls": 480, "max_tokens": 2224320,
        "sample_manifest_reused": True, "frozen_case_manifest_sha256": digest(source / "cases.jsonl"),
        "execution_order": order, "prompt_profiles": profiles,
        "initial_overflow_conditions": sum(not p["fits"] for p in profiles),
        "scoring": CONFIG["scoring"]["evidence"], "statistics": CONFIG["statistics"],
        "historical_budget": {"compact_settled_tokens": 179101, "compact_unknown_reserved_tokens": 4480,
                              "older_pilot_settled_tokens": 69082, "older_pilot_unknown_reserved_tokens": 6884},
        "prior_ledger_sha256": {str(p.relative_to(ROOT)): digest(p) for p in ONLINE_ROOT.glob("*/*/requests.jsonl") if p != run / "requests.jsonl"},
        "method_disclosure": "Unchanged accepted calibration prompts, retrieval, numeric contract, model and per-request limits. E01-only gate, budget, execution and scorer. Production IS1 repair not exercised by E01.",
        "manual_acceptance": "pending", "next_experiment_authorized": False})
    transition("running", run)
    print(json.dumps({"run_dir": str(run), "cases": 120, "condition_runs": 240,
                      "initial_overflows": sum(not p["fits"] for p in profiles)}, ensure_ascii=False), flush=True)


def response_once(run, key, messages, api_key, step, deadline):
    """Crash recovery replays settled raw output, never repeats a sent request."""
    matches = [e for e in transport.history() if e["run_id"] == run.name and e["case_id"] == key["case_id"]
               and e["arm_id"] == key["arm_id"] and e["step"] == step]
    if not matches:
        return transport.invoke(run, key, messages, api_key, step=step, deadline=deadline), False
    assert len(matches) == 1
    event = matches[0]
    assert event["input_sha256"] == fingerprint(transport.make_body(messages, key["arm_id"]))
    if event["event_type"] != "settled" or event["status"] != "completed" or event.get("contract_violations"):
        raise transport.ServiceStop("previous_request_unresolved_or_failed", sent=True)
    response = json.loads((run / event["response_path"]).read_text())
    assert transport.legacy._checked_usage(response) == event["usage"]
    return response, True


def measure(run, case, arm, api_key, stopped=None):
    key = {"protocol_version": PROTOCOL, "experiment_id": "E01", "run_id": run.name,
           "case_id": case["case_id"], "issuer_id": case["issuer_id"], "arm_id": arm, "attempt": 1}
    pred = {**key, "batch": case["batch"], "input_sha256": case["visible_sha256"], "status": "not_run",
            "error_code": None, "result": None, "evidence": [], "model_calls": 0, "tokens": 0,
            "unknown_reserved_tokens": 0, "recovered_steps": []}
    visible = json.loads((ROOT / case["visible_path"]).read_text())
    started, trace, stop = time.monotonic(), [], None
    dest = run / "raw" / case["case_id"] / arm
    dest.mkdir(parents=True, exist_ok=True)
    try:
        if stopped:
            pred.update(error_code="queue_stopped:"+stopped)
        else:
            messages, catalogue = methods.initial(visible, arm, case["kind"])
            prepared = json.loads((run / "initial_inputs" / (case["case_id"]+"__"+arm+".json")).read_text())
            assert messages == prepared["messages"] and catalogue == prepared["catalogue"]
            shown = list(catalogue) if arm == "E-F1" else []
            for step in range(1, transport.LIMITS[arm][2]+1):
                response, cached = response_once(run, key, messages, api_key, step, started+420)
                if cached:
                    pred["recovered_steps"].append(step)
                reply = response["choices"][0]["message"]["content"]
                record = {"step": step, "shown_ids": list(shown), "finish_reason": response["choices"][0].get("finish_reason")}
                trace.append(record)
                obj = methods.old.document(reply)
                if arm == "E-A1" and (step == 1 or "request_ids" in obj):
                    if step == 3:
                        raise ValueError("Final step must submit a verdict")
                    opened = methods.open_ids(reply, catalogue, shown, arm)
                    record["opened_ids"] = opened
                    shown.extend(opened)
                    messages = methods.continue_messages(visible, messages, reply, opened, shown,
                                                         case["kind"], arm, catalogue, final=step == 2)
                else:
                    result = methods.decode_final(reply, shown, visible, case["kind"])
                    pred.update(status="completed", result=result, evidence=result["evidence_ids"])
                    break
    except transport.BudgetStop as exc:
        pred.update(status="budget_blocked", error_code=exc.code)
        if exc.code not in {"input_limit", "case_wall_clock_before_dispatch"}:
            stop = exc.code
    except transport.ServiceStop as exc:
        pred.update(status="timeout" if "timeout" in exc.code.lower() else "failed" if exc.sent else "not_run", error_code=exc.code)
        stop = exc.code
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        pred.update(status="invalid_output", error_code="output_contract", parse_detail=str(exc)[:200])
    record = {"steps": trace, "status": pred["status"], "error_code": pred["error_code"]}
    if (dest / "trace.json").exists():
        assert json.loads((dest / "trace.json").read_text()) == record
    else:
        dump(dest / "trace.json", record)
    own = [e for e in transport.history() if e["run_id"] == run.name and e["case_id"] == case["case_id"] and e["arm_id"] == arm]
    pred.update(raw_output_path=str((dest / "trace.json").relative_to(run)),
                model_calls=len(own), tokens=sum(e["usage"]["total_tokens"] for e in own if e["event_type"] == "settled"),
                unknown_reserved_tokens=sum(e["reservation"]["total_tokens"] for e in own if e["event_type"] != "settled"),
                elapsed_ms=round((time.monotonic()-started)*1000))
    append(run / "predictions.jsonl", pred)
    print(f'batch{case["batch"]}', case["case_id"], arm, pred["status"], pred["error_code"], f'tokens={pred["tokens"]}', flush=True)
    return stop


def execute(run):
    manifest = verify_frozen(run)
    assert not (run / "execution.finished.json").exists(), "Completed runs are immutable"
    existing = rows(run / "predictions.jsonl")
    done = {(p["case_id"], p["arm_id"]) for p in existing}
    assert len(done) == len(existing)
    api_key = credential()
    stop, registry = None, None
    try:
        registry = transport.legacy.check_model(api_key)
    except transport.ServiceStop as exc:
        stop = exc.code
    append(run / "preflight.jsonl", {"at": now(), "model_registry": registry, "stop_reason": stop, "reused_conditions": len(done)})
    for batch in (1, 2, 3):
        for case in [c for c in rows(run / "cases.jsonl") if c["batch"] == batch]:
            for arm in manifest["execution_order"][case["case_id"]]:
                if (case["case_id"], arm) in done:
                    continue
                failure = measure(run, case, arm, api_key, stop)
                stop = stop or failure
        pp = [p for p in rows(run / "predictions.jsonl") if p["batch"] == batch]
        assert len(pp) == 80
        if not (run / f"batch{batch:02}.json").exists():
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
