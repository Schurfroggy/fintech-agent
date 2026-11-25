"""Run only the authorized R01 test experiment, then stop for user acceptance."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import sys

from r01_common import (ACCEPTANCE, CODE, HERE, LOCAL, ROOT, R00, require_current,
                        transition, method_code_hashes, verify_accepted_sources)
from common import PLAN, PROTOCOL, digest, dump, environment, git_state, jsonl, now, protected_snapshot, rows, verify_local_policy
from run_r00 import execute, write_csv
from r00_scoring_v2 import aggregate_cases, score_predictions
from freeze_r01 import freeze
from r01_statistics import aggregate_r01

ARMS = ("R-U", "R-V", "R-P")
BATCHES = ("batch01", "batch02", "batch03")


def prepare():
    require_current({"authorized"})
    accepted = verify_accepted_sources()
    before = verify_local_policy()
    run_id = "R01-compact-v4-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run = LOCAL / "runs/compact-v4/R01" / run_id
    run.mkdir(parents=True)
    freeze_path = freeze(run / "freeze")
    registry = json.loads(Path(freeze_path).read_text())
    if not registry.get("ready_for_predictions", False):
        raise RuntimeError("Reference freeze is not ready for predictions")
    cases = rows(run / "freeze/visible/cases.jsonl")
    assert len(cases) == 90 and Counter(c["batch"] for c in cases) == {b: 30 for b in BATCHES}
    assert all(c["split"] == "test" for c in cases)
    jsonl(run / "cases.jsonl", cases)
    jsonl(run / "requests.jsonl", [])
    jsonl(run / "predictions.jsonl", [])
    (run / "inputs").mkdir()
    (run / "raw").mkdir()
    for case in cases:
        dump(run / "inputs" / (case["case_id"] + ".json"), {**case, "run_id": run_id})
    rng = random.Random(42)
    order = {c["case_id"]: rng.choice([list(ARMS), ["R-V", "R-P", "R-U"], ["R-V", "R-U", "R-P"]]) for c in cases}
    manifest = {"protocol_version": PROTOCOL, "experiment_id": "R01", "run_id": run_id,
                "started_at": now(), "plan_sha256": digest(PLAN), "isolation_protocol_sha256": digest(ROOT / "实验测试规约.md"),
                "acceptance_path": str(ACCEPTANCE.relative_to(ROOT)), "acceptance_sha256": digest(ACCEPTANCE),
                "accepted_source_sha256": accepted["accepted_source_sha256"], "git_before": before,
                "code_commit": before["head"], "code_version": "base commit plus explicitly accepted local repair; exact source hashes recorded",
                "code_sha256": method_code_hashes(), "protected_files_before": protected_snapshot(),
                "freeze_path": str(Path(freeze_path).relative_to(ROOT)), "freeze_sha256": digest(freeze_path),
                "environment": environment(), "model": None, "max_calls": 0, "max_tokens": 0,
                "planned_cases": 90, "planned_condition_runs": 270, "arms": list(ARMS),
                "batches": {b: [c["case_id"] for c in cases if c["batch"] == b] for b in BATCHES},
                "execution_order": order, "test_split_used": True, "development_companies_excluded": True,
                "method_notes": {
                    "R-U": "Pinned upstream 67b5b4609fab507d27fb736978f61e7cfca6d9c4, unchanged by local repairs.",
                    "R-V": "Accepted repaired project vendor extractor; same neutral workbook projection as R00 and R-U.",
                    "R-P": "Accepted repaired native Reader loads a byte-identical copy of the same-case R-V workbook; no re-extraction.",
                    "period_attribution": "R-U/R-V neutral projection infers statement-wide periods; repaired Reader uses canonical cash-balance instant periods. R-P vs R-V may reflect period semantics, not improved amount extraction.",
                    "evaluation_scope": "36 development-frozen common statement/concept targets; exact Decimal and metadata matching; missing references excluded only before predictions.",
                    "scoring_revision": "R00-scoring-v2 exact (statement,concept), no bare-concept fallback.",
                    "statistics": "90-company paired bootstrap, 2000 shared draws, seed42; percentiles95%; degenerate or undefined intervals null."},
                "manual_acceptance": "pending", "next_experiment_authorized": False}
    dump(run / "manifest.started.json", manifest)
    transition("running", run_id)
    print(str(run), flush=True)


def verify_frozen(run):
    manifest = json.loads((run / "manifest.started.json").read_text())
    require_current({"running"}, run.name)
    assert digest(PLAN) == manifest["plan_sha256"]
    assert digest(ACCEPTANCE) == manifest["acceptance_sha256"]
    assert digest(run / "freeze/freeze.json") == manifest["freeze_sha256"]
    registry = json.loads((run / "freeze/freeze.json").read_text())
    for key in ("files_sha256", "source_sha256", "code_and_contract_sha256"):
        for rel, sha in registry.get(key, {}).items():
            if isinstance(sha, str) and digest(ROOT / rel) != sha:
                raise RuntimeError("Frozen reference or source changed: " + rel)
    for rel, sha in manifest["code_sha256"].items():
        if digest(ROOT / rel) != sha:
            raise RuntimeError("Frozen experiment code changed: " + rel)
    assert protected_snapshot() == manifest["protected_files_before"], "Protected source changed during R01"
    assert git_state() == manifest["git_before"], "Git state changed during R01"
    return manifest


def run_batch(run, batch):
    manifest = verify_frozen(run)
    receipt = run / (batch + ".json")
    predictions = rows(run / "predictions.jsonl")
    if receipt.exists():
        old = json.loads(receipt.read_text())
        assert old["condition_records"] == 90
        print(batch + " already completed; not rerunning", flush=True)
        return
    index = BATCHES.index(batch)
    for prior in BATCHES[:index]:
        if not (run / (prior + ".json")).exists():
            raise RuntimeError("Previous batch must complete first")
    cases = [c for c in rows(run / "cases.jsonl") if c["batch"] == batch]
    commands = []
    for number, case in enumerate(cases, 1):
        for arm in manifest["execution_order"][case["case_id"]]:
            if any(p["case_id"] == case["case_id"] and p["arm_id"] == arm for p in predictions):
                continue
            pred, command = execute(run, case, arm, predictions)
            pred.update(experiment_id="R01", batch=batch)
            commands.append(command)
            predictions.append(pred)
            with (run / "predictions.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(pred, ensure_ascii=False, allow_nan=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            print(batch, f"{number}/30", case["issuer_id"], arm, pred["status"], len(pred["result"]), pred["error_code"], flush=True)
            child = run / "raw" / case["case_id"] / arm / "extractor_guard.json"
            if pred["guard_events"] or (child.exists() and json.loads(child.read_text())["events"]):
                raise RuntimeError("Isolation violation retained; stopping before another method")
        verify_frozen(run)
    current = [p for p in predictions if p["batch"] == batch]
    expected = {(c["case_id"], arm) for c in cases for arm in ARMS}
    assert len(current) == 90 and {(p["case_id"], p["arm_id"]) for p in current} == expected
    jsonl(run / (batch + "_commands.jsonl"), commands)
    dump(receipt, {"batch": batch, "completed_at": now(), "companies": 30, "condition_records": 90,
                   "status_counts": dict(Counter(p["status"] for p in current)), "model_calls": 0, "tokens": 0,
                   "scope": "One execution batch within R01; does not authorize another experiment"})


def finalize(run):
    manifest = verify_frozen(run)
    predictions = rows(run / "predictions.jsonl")
    assert len(predictions) == 270
    assert all((run / (batch + ".json")).exists() for batch in BATCHES)
    refs = rows(run / "freeze/reference/facts.jsonl")
    scored = score_predictions(refs, predictions, expected_arms=ARMS)
    descriptive = aggregate_cases(scored, bootstrap_reps=0)
    statistics = aggregate_r01(scored, replicates=2000, seed=42)
    jsonl(run / "case_results.jsonl", scored)
    jsonl(run / "scores.jsonl", [t for r in scored for t in r["target_scores"]])
    jsonl(run / "output_scores.jsonl", [t for r in scored for t in r["output_scores"]])
    dump(run / "results.json", {"protocol_version": PROTOCOL, "experiment_id": "R01", "run_id": run.name,
                               "dataset": "FinAR-Bench official test", "role": "held-out evaluation after accepted dev calibration",
                               **descriptive, "statistics": statistics, "model_calls": 0, "tokens": 0,
                               "manual_acceptance": "pending", "next_experiment_started": False})
    write_csv(run / "case_results.csv", [{**r, "status": r["execution_status"]} for r in scored],
              ["case_id", "issuer_id", "arm_id", "status", "C", "O", "G", "precision", "recall"])
    write_csv(run / "by_statement.csv", descriptive["by_statement"],
              ["arm_id", "statement", "C", "O", "G", "precision", "recall", "n_cases"])
    summary = []
    for arm in descriptive["overall"]:
        stat = next(s for s in statistics["overall"] if s["arm_id"] == arm["arm_id"])
        for metric in ("precision", "recall"):
            interval = stat[metric + "_interval"]
            summary.append({"experiment_id": "R01", "dataset": "FinAR-Bench test", "arm_id": arm["arm_id"],
                            "metric_id": "read_" + metric, "n_planned": 90, "n_attempted": 90,
                            "n_valid": arm["n_valid"], "n_unresolved": 90 - arm["n_valid"],
                            "numerator": arm["C"], "denominator": arm["O" if metric == "precision" else "G"],
                            "value": arm[metric], "lower": interval["lower"], "upper": interval["upper"],
                            "interval_type": "company_paired_bootstrap_percentile95", "interval_status": interval["status"],
                            "unit": "proportion", "mean_tokens": 0, "run_id": run.name})
    write_csv(run / "summary.csv", summary, list(summary[0]))
    write_csv(run / "paired_comparisons.csv", statistics["paired"],
              ["contrast", "metric", "difference", "lower", "upper", "status", "reason", "valid_replicates", "undefined_replicates"])
    manifest.update(ended_at=now(), git_after=git_state(), protected_files_after=protected_snapshot(),
                    tree_preserved=git_state() == manifest["git_before"],
                    protected_files_preserved=protected_snapshot() == manifest["protected_files_before"],
                    observed_status_counts=dict(Counter(p["status"] for p in predictions)),
                    outputs_sha256={p.name: digest(p) for p in run.iterdir() if p.is_file() and p.name != "manifest.started.json"},
                    manual_acceptance="pending", next_experiment_started=False)
    dump(run / "manifest.json", manifest)
    from validate_r01 import validate
    verification = validate(run)
    dump(run / "verification.json", verification)
    passed = verification["status"] == "passed"
    transition("awaiting_user_acceptance" if passed else "needs_review", run.name)
    def pct(value):
        return "不可计算" if value is None else f"{value:.2%}"
    lines = ["# R01 财报字段读取结果", "", "FinAR官方test全部90家公司，FY2023；3批×30公司，每家公司3种方法，共270次条件运行。模型调用0，Token消耗0。", "",
             "| 方法 | C/O/G | Precision（95%区间） | Recall（95%区间） | 有效/计划 |", "| --- | --- | --- | --- | --- |"]
    for arm_id in ARMS:
        row = next(s for s in statistics["overall"] if s["arm_id"] == arm_id)
        parts = []
        for metric in ("precision", "recall"):
            ci = row[metric + "_interval"]
            parts.append(pct(row[metric]) + (f' [{pct(ci["lower"])}, {pct(ci["upper"])}]' if ci["lower"] is not None else f' [区间不可计算：{ci["status"]}]'))
        agg = next(s for s in descriptive["overall"] if s["arm_id"] == arm_id)
        lines.append(f'| {arm_id} | {row["C"]}/{row["O"]}/{row["G"]} | {parts[0]} | {parts[1]} | {agg["n_valid"]}/90 |')
    lines += ["", "| 成对比较 | 指标 | 差值（百分点） | 95%区间（百分点） |", "| --- | --- | ---: | --- |"]
    for pair in statistics["paired"]:
        point = "不可计算" if pair["difference"] is None else f'{pair["difference"] * 100:+.2f}'
        interval = (f'[{pair["lower"] * 100:+.2f}, {pair["upper"] * 100:+.2f}]'
                    if pair["lower"] is not None else f'不可计算：{pair["reason"]}')
        lines.append(f'| {pair["contrast"]} | {pair["metric"]} | {point} | {interval} |')
    lines += ["", "R-U：固定上游解析器；R-V：已验收修复后的项目解析器；R-P：复用R-V相同工作簿的原生Reader。C为精确匹配字段数，O为非空目标输出数，G为预测前冻结的适用参考字段数；Precision=C/O，Recall=C/G。数值容差为0，期间、单位、币种、范围与科目均须匹配。", "",
              "区间采用公司级成对bootstrap，seed=42，共2000次，方法共享抽样公司索引。零分母与退化区间记null并披露。", "",
              "R-U/R-V的中性投影仍按报表推断期间；R-P按科目修复期初/期末现金时点。因此R-P相对R-V的提升可能来自期间语义，不能解释为重新抽取了更多正确金额。", "",
              f'完整性复核：{verification["checks_passed"]}项通过，{verification["checks_failed"]}项失败。失败方法仍保留参考分母；详见逐例CSV和verification.json。', "",
              "此结果限于FY2023中文三表节选的共同目标字段，不等同于官方RMS分数或全文泛化表现。", "",
              "用户验收：待确认。ONLINE-CAL及后续实验未启动。", ""]
    (run / "results.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"run": str(run), "overall": descriptive["overall"], "verification": {k: verification[k] for k in ("status", "checks_passed", "checks_failed")}}, ensure_ascii=False), flush=True)
    if not passed:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("prepare", *BATCHES, "run", "finalize"), required=True)
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare()
        return
    if args.run_dir is None:
        parser.error("--run-dir required")
    run = args.run_dir.resolve()
    if args.phase == "run":
        for batch in BATCHES:
            run_batch(run, batch)
    elif args.phase == "finalize":
        finalize(run)
    else:
        run_batch(run, args.phase)


if __name__ == "__main__":
    main()
