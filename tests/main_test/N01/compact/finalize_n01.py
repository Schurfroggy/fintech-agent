"""Independent raw-output/count audit and N01-only result publication."""
import argparse
from collections import Counter
import csv
from fractions import Fraction
import json
from pathlib import Path

from n01_common import *
import n01_methods as methods
import n01_transport as transport
from n01_statistics import score_cases, aggregate, totals


def csv_out(path, records, columns):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def finalize(run):
    manifest = verify_frozen(run)
    cases, refs, predictions = rows(run / "cases.jsonl"), rows(run / "reference/facts.jsonl"), rows(run / "predictions.jsonl")
    ref_map, case_map = {r["case_id"]: r for r in refs}, {c["case_id"]: c for c in cases}
    expected = {(cid, a) for cid in case_map for a in ARMS}
    checks = []
    def check(name, passed):
        checks.append({"name": name, "passed": bool(passed)})
    check("sixty frozen cases reused without resampling", len(cases) == 60 and digest(run / "cases.jsonl") == manifest["frozen_case_manifest_sha256"])
    check("180 unique first attempts", len(predictions) == len(expected) == 180 and {(p["case_id"], p["arm_id"]) for p in predictions} == expected and all(p["attempt"] == 1 for p in predictions))
    check("all planned statuses recorded", all(p["status"] in {"completed", "not_run", "budget_blocked", "failed", "timeout", "invalid_output"} for p in predictions))
    check("thirty clean distinct companies", len([r for r in refs if not r["has_error"]]) == len({r["issuer_id"] for r in refs if not r["has_error"]}) == 30)
    check("sixty cases from 34 companies", len({c["issuer_id"] for c in cases}) == 34)
    exclusions = set(json.loads((run / "reference/sampling.json").read_text())["excluded_issuers"])
    check("development companies excluded", not exclusions & {c["issuer_id"] for c in cases})
    for b in (1, 2, 3):
        receipt = json.loads((run / f"batch{b:02}.json").read_text())
        check(f"batch {b}:20 cases and 60 outcomes", sum(c["batch"] == b for c in cases) == 20 and receipt["condition_records"] == 60)
        q = Counter(ref_map[c["case_id"]]["stratum"] for c in cases if c["batch"] == b)
        check(f"batch {b}:frozen quotas", q == {"clean": 10, "AE": 2, "CL": 4, "YOY": 3, "MR": 1})
    events = [e for e in transport.history() if e["run_id"] == run.name]
    check("120 requests maximum", len(events) <= 120 and all(e["experiment_id"] == "N01" and e["step"] == 1 for e in events))
    used, held = 0, 0
    for e in events:
        label = e["request_id"]
        body = json.loads((run / e["request_path"]).read_text())
        check(label + ":frozen complete prompt", body["messages"] == json.loads((run / "initial_inputs" / (e["case_id"] + "__" + e["arm_id"] + ".json")).read_text())["messages"])
        check(label + ":request fingerprint", fingerprint(body) == e["input_sha256"])
        count = transport.legacy.count_prompt(body["messages"])
        check(label + ":local count and cap", count == e["counted_prompt_tokens"] and count+64 <= transport.LIMITS[e["arm_id"]][0])
        check(label + ":frozen model parameters", body == transport.make_body(body["messages"], e["arm_id"]))
        if e["event_type"] == "settled":
            native = json.loads((run / e["response_path"]).read_text())
            check(label + ":native usage matches", native["usage"] == e["usage"] and native["model"] == CONFIG["model"]["model"])
            usage = native["usage"]
            check(label + ":usage algebra", usage["total_tokens"] == usage["prompt_tokens"]+usage["completion_tokens"])
            check(label + ":usage within reservation", all(usage[k] <= e["reservation"][k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")))
            used += usage["total_tokens"]
        else:
            check(label + ":unknown preserved", e["event_type"] == "usage_unknown" and e["usage"] is None)
            held += e["reservation"]["total_tokens"]
    check("N01 token envelope", used+held <= 507600)
    check("no service parameter violations", not any(e.get("contract_violations") for e in events))
    for p in predictions:
        cid, arm = p["case_id"], p["arm_id"]
        case = case_map[cid]
        visible = json.loads((ROOT / case["visible_path"]).read_text())
        check(cid + arm + ":input identity", p["issuer_id"] == case["issuer_id"] and p["input_sha256"] == digest(ROOT / case["visible_path"]))
        own = [e for e in events if e["case_id"] == cid and e["arm_id"] == arm]
        check(cid + arm + ":calls and cost", len(own) == p["model_calls"] and p["tokens"] == sum(e["usage"]["total_tokens"] for e in own if e["event_type"] == "settled"))
        if arm == "N-E":
            native = json.loads((run / p["raw_output_path"]).read_text())
            check(cid + arm + ":native rule output", p["result"] == native["result"] == methods.rule_arm(visible)["result"] and not own)
        elif p["status"] == "completed":
            native = json.loads((run / p["raw_output_path"]).read_text())
            check(cid + arm + ":native response decoding", methods.normalize_response(native["choices"][0]["message"]["content"], visible) == p["result"])
    for case in cases:
        actual = [p["arm_id"] for p in predictions if p["case_id"] == case["case_id"]]
        check(case["case_id"] + ":paired execution order", actual == manifest["execution_order"][case["case_id"]])
    scored = score_cases(refs, predictions)
    statistics = aggregate(scored)
    for row in statistics["overall"]:
        arm = row["arm_id"]
        independent = Counter()
        for p in [p for p in predictions if p["arm_id"] == arm]:
            truth = ref_map[p["case_id"]]["has_error"]
            result = p["result"]["verdict"] if p["status"] == "completed" else None
            if truth:
                independent["TP" if result == "difference" else "FN"] += 1
            else:
                independent[{"difference": "FP", "no_difference": "TN"}.get(result, "U_clean")] += 1
        check(arm + ":independent confusion counts", all(row[k] == independent[k] for k in ("TP", "FP", "FN", "TN", "U_clean")))
        exact = Fraction(2*independent["TP"], 2*independent["TP"]+independent["FP"]+independent["FN"])
        check(arm + ":independent F1", row["f1"] == float(exact))
        check(arm + ":failed and unresolved retained", row["TP"]+row["FN"] == 30 and row["FP"]+row["TN"]+row["U_clean"] == 30 and row["n_valid"]+row["n_unresolved"] == 60)
        check(arm + ":FPR uncertainty retained", (row["fpr"] is None) == (row["U_clean"] > 0))
    check("original ledgers preserved", all(digest(ROOT / p) == sha for p, sha in manifest["prior_ledger_sha256"].items()))
    check("original code and user changes preserved", protected_snapshot() == manifest["protected_files_before"] and git_state() == manifest["git_before"])
    check("later experiment not started", not (ONLINE_ROOT / "E01").exists())
    finished = json.loads((run / "execution.finished.json").read_text())
    integrity = all(c["passed"] for c in checks)
    verification = {"status": "passed" if integrity else "failed", "checks_passed": sum(c["passed"] for c in checks),
                    "checks_failed": sum(not c["passed"] for c in checks), "checks": checks, "validated_at": now(),
                    "no_score_threshold": True, "next_experiment_authorized": False}
    jsonl(run / "scores.jsonl", scored)
    dump(run / "verification.json", verification)
    result = {"experiment_id": "N01", "run_id": run.name, "dataset": manifest["dataset"], "n_cases": 60,
              "n_companies": 34, "condition_records": 180, **statistics,
              "model_calls": len(events), "settled_tokens": used, "unknown_reserved_tokens": held,
              "historical_unknown_reserved_tokens": 4480+6884,
              "integrity_passed": integrity, "stop_reason": finished["stop_reason"], "manual_acceptance": "pending",
              "next_experiment_started": False}
    dump(run / "results.json", result)
    csv_out(run / "case_results.csv", scored, ["case_id", "issuer_id", "arm_id", "stratum", "has_error", "status", "verdict", "TP", "FP", "FN", "TN", "U_clean", "target_hit", "tokens", "model_calls", "error_code"])
    summary = []
    for r in statistics["overall"]:
        for metric in ("f1", "fpr"):
            ci = r["intervals"]["f1"] if metric == "f1" else r["fpr_interval"]
            numerator = 2*r["TP"] if metric == "f1" else r["FP"]
            denominator = 2*r["TP"]+r["FP"]+r["FN"] if metric == "f1" else 30
            summary.append({"experiment_id": "N01", "dataset": "FinVerBench rounded visible subset", "arm_id": r["arm_id"],
                "metric_id": "audit_"+metric, "n_planned": 60, "n_attempted": sum(p["status"] != "not_run" for p in predictions if p["arm_id"] == r["arm_id"]),
                "n_valid": r["n_valid"], "n_unresolved": r["n_unresolved"], "numerator": numerator, "denominator": denominator,
                "value": r[metric], "lower": ci["lower"], "upper": ci["upper"], "interval_type": ci.get("type", ci.get("reason")),
                "unit": "proportion", "mean_tokens": r["mean_tokens"], "run_id": run.name,
                "identification_lower": r["fpr_identification_lower"] if metric == "fpr" else None,
                "identification_upper": r["fpr_identification_upper"] if metric == "fpr" else None,
                "clean_unresolved": r["U_clean"] if metric == "fpr" else None})
    csv_out(run / "summary.csv", summary, list(summary[0]))
    csv_out(run / "paired_comparisons.csv", statistics["paired"], list(statistics["paired"][0]))
    stratified = [{"arm_id": a, "stratum": s, **totals([r for r in scored if r["arm_id"] == a and r["stratum"] == s])} for a in ARMS for s in ("clean", "AE", "CL", "YOY", "MR")]
    dump(run / "by_stratum.json", stratified)
    def pct(x):
        return "不可计算" if x is None else f"{x:.2%}"
    lines = ["# N01 数值错误检测与误报控制", "", "FinVerBench取整可见子集，60例、34家公司；无错30例，有错30例（AE 6、CL 12、YOY 9、MR 3）。正式样本排除全部pilot公司；三组同题配对。", "",
             "| 方法 | 错误检测F1（95%区间） | 无错误报率FPR | 无错未决/30 | 平均Token/例 |", "| --- | --- | --- | ---: | ---: |"]
    for r in statistics["overall"]:
        ci = r["intervals"]["f1"]
        f1 = pct(r["f1"]) + (f' [{pct(ci["lower"])}, {pct(ci["upper"])}]' if ci["lower"] is not None else f' [区间不可计算：{ci["reason"]}]')
        fpr = (f'[{pct(r["fpr_identification_lower"])}, {pct(r["fpr_identification_upper"])}]（识别区间）' if r["U_clean"] else pct(r["fpr"]))
        lines.append(f'| {r["arm_id"]} | {f1} | {fpr} | {r["U_clean"]}/30 | {r["mean_tokens"]:.1f} |')
    lines += ["", "| 方法 | TP | FP | FN | TN | 无错未决 | 输出格式有效/60 | 有效二分类/60 |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in statistics["overall"]:
        lines.append(f'| {r["arm_id"]} | {r["TP"]} | {r["FP"]} | {r["FN"]} | {r["TN"]} | {r["U_clean"]} | {r["n_format_valid"]}/60 | {r["n_valid"]}/60 |')
    pair = statistics["paired"][0]
    lines += ["", f'N-H−N-L 的F1差值：{pair["difference"]*100:+.2f}个百分点；95%区间：'+(f'[{pair["lower"]*100:+.2f}, {pair["upper"]*100:+.2f}]个百分点。' if pair["lower"] is not None else f'不可计算（{pair["reason"]}）。'),
              "", f'模型：{CONFIG["model"]["model"]}；非思考、temperature=0.2、top_p=0.95。请求{len(events)}次，已结算{used} Token，本轮未知预留{held} Token。',
              f'记录完整性：{verification["checks_passed"]}项通过、{verification["checks_failed"]}项失败；服务停止原因：{finished["stop_reason"] or "无"}。', "",
              "N-E：确定性规则；N-L：模型直接判断；N-H：模型结合规则发现。TP为正确告警，FP为无错案例告警，FN为有错案例未告警，TN仅为无错且明确判为无错。",
              "F1=2TP/(2TP+FP+FN)，有错案例的待复核、失败和未执行均计FN。无错未决不计TN；其FPR识别区间为[FP/30,(FP+U)/30]，不是95%置信区间。无未决时，FPR的Wilson区间见机器可读结果。",
              "F1及配对差值使用公司聚类bootstrap，2000次、seed=42、三方法共享抽样索引；不能将同公司的案例视作独立公司。退化区间记null。目标定位命中仅作诊断，不改变案例检错分数。",
              "本结果限于作者取整诊断数据和人为1:1错误比例，不等同完整FinVerBench官方成绩，不代表自然错误发生率，也不评价完整生产审计工作流。",
              "所有首次预定尝试及失败均保留，无自动重试或按分数替换样本。ONLINE-CAL结果不并入本表。", "",
              "用户验收待确认；E01未启动。", ""]
    with (run / "results.md").open("x") as stream:
        stream.write("\n".join(lines))
    manifest.update(ended_at=now(), git_after=git_state(), protected_files_after=protected_snapshot(),
                    observed_status_counts=dict(Counter(p["status"] for p in predictions)),
                    outputs_sha256={p.name: digest(p) for p in run.iterdir() if p.is_file() and p.name != "manifest.started.json"},
                    model_calls=len(events), settled_tokens=used, unknown_reserved_tokens=held,
                    manual_acceptance="pending", next_experiment_started=False)
    dump(run / "manifest.json", manifest)
    transition("awaiting_user_acceptance" if integrity and not finished["stop_reason"] else "needs_review", run)
    print(json.dumps({"overall": statistics["overall"], "paired": statistics["paired"], "model_calls": len(events),
                      "settled_tokens": used, "verification": {k: verification[k] for k in ("status", "checks_passed", "checks_failed")}}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    finalize(parser.parse_args().run_dir.resolve())
