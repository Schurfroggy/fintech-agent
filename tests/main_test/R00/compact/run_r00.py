"""Execute only R00, in two internal stages, then await explicit user acceptance."""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from common import (BASELINE, CODE, LOCAL, PLAN, PROTOCOL, ROOT, STATE, clean_env, digest,
                    dump, environment, git_state, jsonl, now, protected_snapshot,
                    require_authorized, rows, transition, verify_local_policy)
from freeze_r00 import freeze
from r00_scoring import aggregate_cases, score_predictions

ARMS = ("R-U", "R-V", "R-P")


def write_csv(path, data, columns):
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(data)


def prepare():
    require_authorized("R00")
    before = verify_local_policy()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run_id = "R00-compact-v4-" + stamp
    run = LOCAL / "runs/compact-v4/R00" / run_id
    run.mkdir(parents=True)
    registry_path = freeze(run / "freeze")
    registry = json.loads(registry_path.read_text())
    cases = rows(run / "freeze/visible/cases.jsonl")
    jsonl(run / "cases.jsonl", cases)
    jsonl(run / "requests.jsonl", [])
    (run / "inputs").mkdir()
    (run / "raw").mkdir()
    (run / "predictions.jsonl").touch(exist_ok=False)
    for case in cases:
        dump(run / "inputs" / (case["case_id"] + ".json"), {**case, "run_id": run_id})
    rng = random.Random(42)
    orders = {}
    for case in cases:
        # R-P depends on R-V. Randomize among valid topological orders.
        orders[case["case_id"]] = rng.choice([list(ARMS), ["R-V", "R-P", "R-U"], ["R-V", "R-U", "R-P"]])
    method_paths = [CODE / name for name in ("common.py", "freeze_r00.py", "r00_runtime.py", "r00_scoring.py", "run_r00.py", "test_r00_scoring.py", "validate_r00.py")]
    manifest = {"protocol_version": PROTOCOL, "experiment_id": "R00", "run_id": run_id,
                "started_at": now(), "plan_sha256": digest(PLAN), "isolation_protocol_sha256": digest(ROOT / "实验测试规约.md"),
                "execution_policy": json.loads(STATE.read_text()), "git_before": before,
                "code_commit": BASELINE, "code_sha256": {str(p.relative_to(ROOT)): digest(p) for p in method_paths},
                "protected_files_before": protected_snapshot(), "freeze_path": str(registry_path.relative_to(ROOT)),
                "freeze_sha256": digest(registry_path), "dataset_revision": registry.get("dataset_revision", "a75026d0f2302432b7e52463865090f753d02bf6"),
                "environment": environment(), "model": None, "budget": {"max_calls": 0, "max_tokens": 0},
                "planned_cases": 10, "planned_condition_runs": 30, "arms": list(ARMS),
                "initial_case_ids": registry["initial_case_ids"], "remaining_case_ids": registry["remaining_case_ids"],
                "execution_order": orders, "commands": [], "test_split_used": False,
                "method_notes": {"R-U/R-V": "Identical neutral workbook projection; actual period/unit/scope preserved; no gold correction.",
                                 "R-P": "Native Reader load/validate/export with run_extraction returning a byte-identical copy of R-V workbook. No re-extraction, no production audit call.",
                                 "source_calibration": "Numbered Chinese headings and split EPS labels handled only in the independent source-reference reader."},
                "acceptance": "Completing or validating R00 does not authorize R01; explicit user acceptance is required."}
    dump(run / "manifest.started.json", manifest)
    transition("R00", "running", run_id)
    print(str(run), flush=True)


def verify_frozen(run):
    manifest = json.loads((run / "manifest.started.json").read_text())
    if digest(PLAN) != manifest["plan_sha256"]:
        raise RuntimeError("Design changed after freeze")
    for rel, sha in manifest["code_sha256"].items():
        if digest(ROOT / rel) != sha:
            raise RuntimeError("Frozen experiment code changed: " + rel)
    registry = json.loads((run / "freeze/freeze.json").read_text())
    if digest(run / "freeze/freeze.json") != manifest["freeze_sha256"]:
        raise RuntimeError("Frozen registry changed")
    for rel, sha in registry["files_sha256"].items():
        if digest(ROOT / rel) != sha:
            raise RuntimeError("Frozen input or reference changed: " + rel)
    if manifest["protected_files_before"] != protected_snapshot() or git_state() != manifest["git_before"]:
        raise RuntimeError("Protected baseline or Git state changed")
    return manifest


def execute(run, case, arm, previous):
    cid = case["case_id"]
    work = LOCAL / "work/compact-v4" / run.name / cid / arm
    work.parent.mkdir(parents=True, exist_ok=True)
    raw = run / "raw" / cid / arm
    raw.mkdir(parents=True)
    common = {"protocol_version": PROTOCOL, "experiment_id": "R00", "run_id": run.name,
              "case_id": cid, "issuer_id": case["issuer_id"], "arm_id": arm, "attempt": 1,
              "input_sha256": case["pdf_sha256"], "model_calls": 0, "tokens": 0}
    command = [sys.executable, "-B", str(CODE / "r00_runtime.py"), "--case", str(run / "inputs" / (cid + ".json")),
               "--arm", arm, "--work", str(work)]
    if arm == "R-P":
        rv = next((p for p in previous if p["case_id"] == cid and p["arm_id"] == "R-V"), None)
        if not rv or not rv.get("workbook_path"):
            return {**common, "status": "failed", "result": [], "error_code": "R-V_dependency_failed", "elapsed_ms": 0,
                    "raw_output_path": None, "workbook_path": None, "workbook_sha256": None, "guard_events": []}, command
        command += ["--paired-workbook", str(run / rv["workbook_path"]), "--paired-sha256", rv["workbook_sha256"]]
    started = time.monotonic()
    timed_out = False
    with (raw / "execution.stdout.log").open("w") as out, (raw / "execution.stderr.log").open("w") as err:
        proc = subprocess.Popen(command, cwd=work.parent, env=clean_env(work), stdout=out, stderr=err, start_new_session=True)
        try:
            returncode = proc.wait(timeout=420)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            returncode = proc.returncode
    if work.exists():
        for f in work.iterdir():
            if f.is_file():
                shutil.copyfile(f, raw / f.name)
    record = {**common, "status": "timeout" if timed_out else "failed", "result": [],
              "elapsed_ms": round((time.monotonic() - started) * 1000), "error_code": "wall_clock_420s" if timed_out else f"exit_{returncode}",
              "raw_output_path": None, "workbook_path": None, "workbook_sha256": None, "guard_events": []}
    if (raw / "result.json").is_file() and not timed_out:
        output = json.loads((raw / "result.json").read_text())
        for key in ("case_id", "issuer_id", "arm_id", "input_sha256", "model_calls", "tokens"):
            if output[key] != common[key]:
                raise RuntimeError("Worker identity or budget differs: " + key)
        record.update(status=output["status"], result=output["fields"], error_code=output["error_code"],
                      raw_output_path=str((raw / "result.json").relative_to(run)), native_status=output["native_status"],
                      guard_events=output["guard_events"], workbook_sha256=output["workbook_sha256"])
        if output["workbook"]:
            record["workbook_path"] = str((raw / output["workbook"]).relative_to(run))
        if output["reader_path"]:
            record["reader_path"] = str((raw / output["reader_path"]).relative_to(run))
    record["work_directory"] = str(work.relative_to(ROOT))
    return record, command


def calibration_checks(run, cases, predictions):
    failures = []
    for case in cases:
        cid = case["case_id"]
        grouped = {r["arm_id"]: r for r in predictions if r["case_id"] == cid}
        if set(grouped) != set(ARMS):
            failures.append(cid + ":missing_condition")
            continue
        for arm, pred in grouped.items():
            if pred["status"] not in {"completed", "partial"} or not pred["result"] or not pred["workbook_path"]:
                failures.append(cid + ":" + arm + ":no_scoreable_native_output")
            if pred["guard_events"]:
                failures.append(cid + ":" + arm + ":guard_violation")
            if any("2023-12-31" not in str(f.get("period")) for f in pred["result"]):
                failures.append(cid + ":" + arm + ":unexpected_year")
            for filename in ("extractor_guard.json",):
                f = run / "raw" / cid / arm / filename
                if f.exists() and json.loads(f.read_text())["events"]:
                    failures.append(cid + ":" + arm + ":extractor_guard_violation")
        if grouped["R-V"]["workbook_sha256"] != grouped["R-P"]["workbook_sha256"]:
            failures.append(cid + ":paired_workbook_mismatch")
    return failures


def phase(run, which):
    state = json.loads(STATE.read_text())
    if state["current_experiment"] != "R00" or state["status"] != "running" or state["run_id"] != run.name:
        raise RuntimeError("R00 run does not match the current acceptance gate")
    manifest = verify_frozen(run)
    ids = manifest["initial_case_ids"] if which == "first2" else manifest["remaining_case_ids"]
    if which == "remainder":
        gate = json.loads((run / "calibration_gate.json").read_text())
        if not gate["passed"]:
            raise RuntimeError("Initial calibration has not passed its technical checks")
    cases = [c for c in rows(run / "cases.jsonl") if c["case_id"] in ids]
    predictions = rows(run / "predictions.jsonl")
    commands = []
    for case in cases:
        for arm in manifest["execution_order"][case["case_id"]]:
            if any(p["case_id"] == case["case_id"] and p["arm_id"] == arm for p in predictions):
                continue  # Resume completed attempts without rerunning or overwriting.
            pred, command = execute(run, case, arm, predictions)
            commands.append(command)
            predictions.append(pred)
            with (run / "predictions.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(pred, ensure_ascii=False, allow_nan=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            print(case["issuer_id"], arm, pred["status"], len(pred["result"]), pred["error_code"], flush=True)
    verify_frozen(run)
    dump(run / (which + "_commands.json"), commands)
    if which == "first2":
        failures = calibration_checks(run, cases, predictions)
        dump(run / "calibration_gate.json", {"at": now(), "passed": not failures, "case_ids": ids, "failures": failures,
                                                "scope": "Within R00 only; checks input year, native artifacts, workbook pairing and zero-network operation. This is not user acceptance and cannot authorize R01."})
        if failures:
            raise RuntimeError("Initial R00 technical checks failed: " + str(failures))


def finalize(run):
    manifest = verify_frozen(run)
    predictions = rows(run / "predictions.jsonl")
    references = rows(run / "freeze/reference/facts.jsonl")
    if len(predictions) != 30:
        raise RuntimeError("R00 requires exactly 30 status records before finalization")
    scored = score_predictions(references, predictions, expected_arms=ARMS)
    aggregate = aggregate_cases(scored, bootstrap_reps=0)
    jsonl(run / "case_results.jsonl", scored)
    jsonl(run / "scores.jsonl", [r for case in scored for r in case["target_scores"]])
    jsonl(run / "output_scores.jsonl", [r for case in scored for r in case["output_scores"]])
    dump(run / "results.json", {"protocol_version": PROTOCOL, "experiment_id": "R00", "run_id": run.name,
                               "role": "development calibration, not held-out test", **aggregate,
                               "model_calls": 0, "tokens": 0, "user_acceptance": "pending", "next_experiment_started": False})
    columns = ["case_id", "issuer_id", "arm_id", "status", "C", "O", "G", "precision", "recall"]
    write_csv(run / "case_results.csv", scored, columns)
    write_csv(run / "by_statement.csv", aggregate["by_statement"], ["arm_id", "statement", "C", "O", "G", "precision", "recall", "n_cases"])
    summary = []
    for a in aggregate["overall"]:
        for metric, value, denominator in (("read_precision", a["precision"], a["O"]), ("read_recall", a["recall"], a["G"])):
            summary.append({"protocol_version": PROTOCOL, "experiment_id": "R00", "run_id": run.name, "dataset": "FinAR-Bench dev",
                            "arm_id": a["arm_id"], "metric_id": metric, "n_planned": 10, "n_attempted": 10,
                            "n_valid": sum(p["status"] in {"completed", "partial"} for p in predictions if p["arm_id"] == a["arm_id"]),
                            "n_unresolved": sum(p["status"] not in {"completed", "partial"} for p in predictions if p["arm_id"] == a["arm_id"]),
                            "numerator": a["C"], "denominator": denominator, "value": value, "lower": None, "upper": None,
                            "interval_type": "development_descriptive_counts", "unit": "proportion", "mean_tokens": 0})
    write_csv(run / "summary.csv", summary, list(summary[0]))
    reasons = Counter(reason for case in scored for row in case["output_scores"] for reason in row.get("mismatches", row.get("reasons", [])))
    manifest.update(ended_at=now(), git_after=git_state(), protected_files_after=protected_snapshot(),
                    tree_preserved=git_state() == manifest["git_before"],
                    protected_files_preserved=protected_snapshot() == manifest["protected_files_before"],
                    observed_status_counts=dict(Counter(p["status"] for p in predictions)),
                    outputs_sha256={p.name: digest(p) for p in run.iterdir() if p.is_file() and p.name != "manifest.started.json"},
                    user_acceptance="pending", next_experiment_started=False)
    dump(run / "manifest.json", manifest)
    def pct(v):
        return "不可计算" if v is None else f"{v:.2%}"
    lines = ["# R00 开发集离线校准结果", "", f"运行：`{run.name}`。10家公司、30次方法条件运行，模型调用0、Token消耗0。", "",
             "| 方法 | 正确字段C | 返回字段O | 参考字段G | Precision | Recall |", "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for a in aggregate["overall"]:
        lines.append(f'| {a["arm_id"]} | {a["C"]} | {a["O"]} | {a["G"]} | {pct(a["precision"])} | {pct(a["recall"])} |')
    lines += ["", "R-U：固定上游解析器。R-V：项目内置解析器。R-P：使用R-V同一字节工作簿的原生Reader标准化与质检。", "",
              "Precision=C/O，表示返回的目标值中正确的比例；Recall=C/G，表示全部适用目标字段中正确提取的比例。科目、期间、币种、范围、单位及数值均须一致，数值容差为0。无效、重复、错误期间的非空输出保留在O中，失败样本仍保留G。", "",
              "本轮是开发集校准，报告计数和描述性比例，不作为正式测试集分数或显著性结论。原始输出、逐字段比较与返回值计数均可从JSONL及CSV复核。", "",
              "## 三表分组", "", "| 方法 | 报表 | C/O | C/G |", "| --- | --- | ---: | ---: |"]
    for a in aggregate["by_statement"]:
        lines.append(f'| {a["arm_id"]} | {a["statement"]} | {a["C"]}/{a["O"]} | {a["C"]}/{a["G"]} |')
    lines += ["", "用户验收：待确认。R01及后续实验尚未启动。", ""]
    (run / "results.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"run": str(run), "overall": aggregate["overall"]}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("prepare", "first2", "remainder", "finalize"), required=True)
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare()
    elif args.run_dir is None:
        parser.error("--run-dir is required")
    elif args.phase == "finalize":
        finalize(args.run_dir.resolve())
    else:
        phase(args.run_dir.resolve(), args.phase)


if __name__ == "__main__":
    main()
