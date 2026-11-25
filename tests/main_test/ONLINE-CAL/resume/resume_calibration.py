"""Explicit post-recharge continuation, preserving successful and failed history.

Run-local attempt=1 is retained for the frozen method interface; the receipt
identifies the one global attempt=2 after the user's explicit retry instruction.
Only reservation policy is substituted; prompts, decoding and inputs are unchanged.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
from unittest.mock import patch

import resume_policy as policy
from online_common import (ROOT, LOCAL, PLAN, STATE, ONLINE_ROOT, append, digest, dump, git_state,
                           jsonl, now, protected_snapshot, require_current, rows, transition, verify_frozen)
import run_calibration as driver
import transport
from finalize_calibration import finalize

HERE = Path(__file__).resolve().parent
PARENT = ONLINE_ROOT / "ONLINE-CAL" / policy.PARENT_ID


def prepare():
    state = require_current({"needs_review"}, PARENT)
    assert sys.executable == str(ROOT / ".venv/bin/python")
    manifest = json.loads((PARENT / "manifest.started.json").read_text())
    assert digest(PLAN) == manifest["plan_sha256"]
    assert git_state() == manifest["git_before"] and protected_snapshot() == manifest["protected_files_before"]
    for group in ("code_sha256", "input_sha256"):
        for name, sha in manifest[group].items():
            assert digest(ROOT / name) == sha, name
    events = transport.history()
    assert len(events) == 1 and policy.reviewed(events[0])
    response_path = PARENT / events[0]["response_path"]
    response = json.loads(response_path.read_text())
    assert response["code"] == 30001 and "insufficient" in response["message"]
    prior = rows(PARENT / "predictions.jsonl")
    completed = [p for p in prior if p["status"] == "completed"]
    assert len(completed) == 2 and all(p["arm_id"] == "N-E" for p in completed)
    run = ONLINE_ROOT / "ONLINE-CAL" / ("ONLINE-CAL-recharged-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    run.mkdir()
    for folder in ("visible", "reference", "initial_inputs", "formal-freeze"):
        shutil.copytree(PARENT / folder, run / folder)
    for name in ("cases.jsonl", "historical-ledger-review.json"):
        shutil.copyfile(PARENT / name, run / name)
    jsonl(run / "requests.jsonl", [])
    reused = []
    raw_hashes = {}
    for p in completed:
        src = PARENT / "raw" / p["case_id"] / "N-E"
        dst = run / "raw" / p["case_id"] / "N-E"
        shutil.copytree(src, dst)
        raw_hashes.update({str(f.relative_to(ROOT)): digest(f) for f in src.rglob("*") if f.is_file()})
        reused.append({**p, "run_id": run.name, "reused_run_id": PARENT.name, "reused_original_attempt": p["attempt"]})
    jsonl(run / "predictions.jsonl", reused)
    receipt = {"authorized_at": now(), "user_statement": "已经充值了，继续完成这一步在线校准，之前完成的结果直接复用。已经充值了，继续实验",
               "parent_run_id": PARENT.name, "reused_conditions": 2, "new_online_conditions": 8,
               "parent_predictions_sha256": digest(PARENT / "predictions.jsonl"),
               "parent_requests_sha256": digest(PARENT / "requests.jsonl"),
               "parent_results_sha256": digest(PARENT / "results.json"),
               "reused_raw_sha256": raw_hashes, "reviewed_error_response_sha256": digest(response_path),
               "reviewed_request_id": policy.REVIEWED_ID, "retained_unknown_reserve": 4480,
               "retry_condition": {"case_id": policy.CASE_ID, "arm_id": "N-H", "global_attempt": 2},
               "run_local_attempt": 1, "old_pilot_reserve_separate": 6884,
               "limits": "Original combined ONLINE-CAL ceilings of 12 requests and 53992 tokens retained, including prior failed request/reserve",
               "retry_basis": "User explicitly reports recharge and requests continuation; HTTP402 was reviewed; no automatic retry of any new failure",
               "methods_changed": False, "formal_samples_resampled": False, "next_experiment_authorized": False,
               "state_before": state}
    dump(run / "resume-receipt.json", receipt)
    manifest.update(run_id=run.name, started_at=now(), parent_run_id=PARENT.name,
                    reuse="Two N-E results reused; all eight online conditions pending; one explicit HTTP402 retry",
                    attempt_scope="Run-local IDs; one N-H condition is global attempt 2; see resume-receipt.json",
                    reservation_policy="Reviewed HTTP402 retains full budget, counts against 12 calls; any new unknown stops dispatch")
    manifest["code_sha256"].update({str(p.relative_to(ROOT)): digest(p) for p in HERE.glob("*.py")})
    manifest["input_sha256"].update({str(p.relative_to(ROOT)): digest(p) for name in ("visible", "reference", "initial_inputs", "formal-freeze")
                                     for p in (run / name).rglob("*") if p.is_file()})
    for p in (run / "cases.jsonl", run / "resume-receipt.json", PARENT / "predictions.jsonl", PARENT / "requests.jsonl"):
        manifest["input_sha256"][str(p.relative_to(ROOT))] = digest(p)
    dump(run / "manifest.started.json", manifest)
    transition("running", run)
    verify_frozen(run)
    print(str(run), flush=True)


def execute(run):
    verify_frozen(run)
    assert not rows(run / "requests.jsonl"), "A new run cannot automatically repeat online requests"
    saved = rows(run / "predictions.jsonl")
    assert len(saved) == 2 and all(p["status"] == "completed" and p["arm_id"] == "N-E" for p in saved)
    done = {(p["case_id"], p["arm_id"]) for p in saved}
    api_key = driver.credential()
    stop, registry = None, None
    try:
        registry = driver.legacy.check_model(api_key)
    except transport.ServiceStop as exc:
        stop = exc.code
    dump(run / "account-preflight.json", {"at": now(), "registry": registry, "stop_reason": stop,
                                           "user_reported_recharge": True, "balance_confirmed": False})
    with patch.object(transport, "reservation_check", policy.reservation_check):
        for case in rows(run / "cases.jsonl"):
            for arm in case["arm_ids"]:
                verify_frozen(run)
                if (case["case_id"], arm) in done:
                    print(case["case_id"], arm, "reused", flush=True)
                    continue
                if stop:
                    append(run / "predictions.jsonl", {**driver.key(run, case, arm), "input_sha256": case["visible_sha256"],
                           "status": "not_run", "error_code": "queue_stopped:" + stop, "result": None, "evidence": [],
                           "elapsed_ms": None, "raw_output_path": None, "model_calls": 0, "tokens": 0, "unknown_reserved_tokens": 0})
                    continue
                stop = driver.measure(run, case, arm, api_key)
    dump(run / "execution.finished.json", {"ended_at": now(), "stop_reason": stop,
                                           "reused_conditions": 2, "formal_predictions_started": False})


def finish(run):
    verify_frozen(run)
    receipt = json.loads((run / "resume-receipt.json").read_text())
    for name in ("predictions", "requests", "results"):
        assert digest(PARENT / (name + (".json" if name == "results" else ".jsonl"))) == receipt["parent_" + name + "_sha256"]
    before = [p for p in rows(PARENT / "predictions.jsonl") if p["status"] == "completed"]
    after = [p for p in rows(run / "predictions.jsonl") if p["arm_id"] == "N-E"]
    assert len(after) == len(before) == 2
    for old, new in zip(before, after):
        normalized = {k: v for k, v in new.items() if k not in {"reused_run_id", "reused_original_attempt"}}
        normalized["run_id"] = PARENT.name
        assert normalized == old
    for name, sha in receipt["reused_raw_sha256"].items():
        old = ROOT / name
        assert digest(old) == digest(run / old.relative_to(PARENT)) == sha
    events = transport.history()
    charged = sum(e["usage"]["total_tokens"] if e["event_type"] == "settled" else e["reservation"]["total_tokens"] for e in events)
    assert len(events) <= 12 and charged <= 53992
    assert sum(policy.reviewed(e) for e in events) == 1
    provenance = {"status": "passed", "completed_conditions_reused_exactly": 2,
                  "old_records_unchanged": True, "formal_manifest_reused": True,
                  "all_calibration_requests_including_failed": len(events),
                  "all_calibration_tokens_settled_plus_reserved": charged,
                  "reviewed_unknown_reserve_retained": 4480, "earlier_pilot_reserve_separate": 6884}
    dump(run / "reuse-verification.json", provenance)
    finalize(run)
    note = ("# 充值后续跑与结果复用说明\n\n"
            "上次完成的2条N-E结果及原始文件原样复用，未重跑；样本、提示、模型、输出契约和正式清单未改。"
            "上次HTTP402失败记录保留；对应N-H条件为用户明确授权的第二次全局尝试，其余在线条件为首次尝试。\n\n"
            f"含上次失败在内，本项校准累计{len(events)}次模型请求；已结算与保守预留合计{charged} Token。"
            "其中上次HTTP402的4480 Token仍为未知预留，不作为实耗；更早pilot另保留6884 Token。所有新失败均不自动重试。\n\n")
    with (run / "results-with-resume.md").open("x") as stream:
        stream.write(note + (run / "results.md").read_text())
    print(json.dumps(provenance, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "run", "finish"))
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare()
    else:
        assert args.run_dir
        (execute if args.phase == "run" else finish)(args.run_dir.resolve())
