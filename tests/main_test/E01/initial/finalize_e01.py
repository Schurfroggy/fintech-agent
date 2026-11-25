"""Independent reconstruction of E01 prompts, output contracts and accounting."""
import argparse
from collections import Counter
import csv
from datetime import datetime
import json
from pathlib import Path

from e01_common import *
import methods
import e01_transport as transport
from e01_statistics import aggregate, score_cases, totals


def finalize(run):
    m = verify_frozen(run)
    finished = json.loads((run / "execution.finished.json").read_text())
    cases, refs = rows(run / "cases.jsonl"), rows(run / "reference/reference.jsonl")
    predictions = rows(run / "predictions.jsonl")
    events = [e for e in transport.history() if e["run_id"] == run.name]
    checks = []
    def check(name, ok):
        checks.append({"name": name, "passed": bool(ok)})
    check("120 distinct companies", len(cases) == len({c["issuer_id"] for c in cases}) == 120)
    check("240 unique first-attempt conditions", len(predictions) == 240 and
          {(p["case_id"], p["arm_id"]) for p in predictions} == {(c["case_id"], a) for c in cases for a in ARMS})
    check("four reference quotas", Counter(r["stratum"] for r in refs) == {"ie_false": 30, "ie_true": 30, "numeric_false": 30, "numeric_true": 30})
    check("development companies excluded", not {c["issuer_id"] for c in cases} & set(json.loads((run / "reference/sampling.json").read_text())["excluded_development_ciks"]))
    ablation = rows(run / "reference/E08-preselected.jsonl")
    check("E08 subset retained without execution", len(ablation) == len({r["case_id"] for r in ablation}) == 24 and
          all(e["experiment_id"] == "E01" for e in events) and not any(e["experiment_id"] == "E08" for e in transport.history()))
    for event in events:
        tag = event["case_id"]+":"+event["arm_id"]+f':{event["step"]}'
        body = json.loads((run / event["request_path"]).read_text())
        check(tag+":request hash", fingerprint(body) == event["input_sha256"])
        check(tag+":payload frozen", body == transport.make_body(body["messages"], event["arm_id"]))
        check(tag+":prompt counted", transport.legacy.count_prompt(body["messages"]) == event["counted_prompt_tokens"])
        cap, output, steps = transport.LIMITS[event["arm_id"]]
        check(tag+":caps", event["counted_prompt_tokens"]+64 <= cap and 1 <= event["step"] <= steps and
              event["reservation"] == {"prompt_tokens": cap, "completion_tokens": output, "total_tokens": cap+output})
        if event["event_type"] == "settled":
            raw = json.loads((run / event["response_path"]).read_text())
            usage = event["usage"]
            check(tag+":settlement recomputed", transport.legacy._checked_usage(raw) == usage)
            check(tag+":provider contract", not event["contract_violations"] and raw.get("model") == CONFIG["model"]["model"])
            check(tag+":bounded usage", usage["prompt_tokens"] <= cap and usage["completion_tokens"] <= output and
                  usage["total_tokens"] == usage["prompt_tokens"]+usage["completion_tokens"])
        else:
            check(tag+":unknown usage retained", event["usage"] is None and event["event_type"] in {"reserved", "usage_unknown"})
    case_map = {c["case_id"]: c for c in cases}
    for p in predictions:
        case, arm = case_map[p["case_id"]], p["arm_id"]
        tag = p["case_id"]+":"+arm
        own = sorted([e for e in events if e["case_id"] == p["case_id"] and e["arm_id"] == arm], key=lambda e: e["step"])
        check(tag+":identity", p["run_id"] == run.name and p["experiment_id"] == "E01" and p["attempt"] == 1 and
              p["input_sha256"] == case["visible_sha256"] and p["issuer_id"] == case["issuer_id"] and p["batch"] == case["batch"])
        check(tag+":usage", p["model_calls"] == len(own) and
              p["tokens"] == sum(e["usage"]["total_tokens"] for e in own if e["event_type"] == "settled") and
              p["unknown_reserved_tokens"] == sum(e["reservation"]["total_tokens"] for e in own if e["event_type"] != "settled"))
        check(tag+":first attempt steps", [e["step"] for e in own] == list(range(1, len(own)+1)))
        visible = json.loads((ROOT / case["visible_path"]).read_text())
        check(tag+":gold absent from visible schema", set(visible) == {"claim", "report", "source_url", "documents"})
        messages, catalogue = methods.initial(visible, arm, case["kind"])
        prepared = json.loads((run / "initial_inputs" / (p["case_id"]+"__"+arm+".json")).read_text())
        check(tag+":initial reconstruction", prepared["messages"] == messages and prepared["catalogue"] == catalogue)
        shown = list(catalogue) if arm == "E-F1" else []
        recomputed, parse_error, reconstructed_trace = None, None, []
        for event in own:
            step = event["step"]
            body = json.loads((run / event["request_path"]).read_text())
            check(tag+f":step{step}:only allowed visible evidence", body == transport.make_body(messages, arm))
            if event["event_type"] != "settled" or event["status"] != "completed":
                break
            response = json.loads((run / event["response_path"]).read_text())
            try:
                reply = response["choices"][0]["message"]["content"]
                record = {"step": step, "shown_ids": list(shown), "finish_reason": response["choices"][0].get("finish_reason")}
                reconstructed_trace.append(record)
                obj = methods.old.document(reply)
                if arm == "E-A1" and (step == 1 or "request_ids" in obj):
                    if step == 3:
                        raise ValueError("Final step must submit a verdict")
                    opened = methods.open_ids(reply, catalogue, shown, arm)
                    check(tag+f":step{step}:new full units", len(opened) <= 3 and not set(opened) & set(shown))
                    record["opened_ids"] = opened
                    shown.extend(opened)
                    messages = methods.continue_messages(visible, messages, reply, opened, shown, case["kind"], arm, catalogue, final=step == 2)
                else:
                    recomputed = methods.decode_final(reply, shown, visible, case["kind"])
            except (ValueError, TypeError, KeyError, IndexError) as exc:
                parse_error = str(exc)[:200]
                break
        trace = json.loads((run / p["raw_output_path"]).read_text())
        check(tag+":trace reconstructed", trace["steps"] == reconstructed_trace)
        check(tag+":five full units", len(shown) <= 5 and len(shown) == len(set(shown)))
        if p["status"] == "completed":
            check(tag+":result reconstructed", recomputed is not None and parse_error is None and p["result"] == recomputed)
            check(tag+":citations opened", set(p["evidence"]) <= set(shown) and p["evidence"] == p["result"]["evidence_ids"])
        elif p["status"] == "invalid_output":
            check(tag+":invalid output reproduced", parse_error is not None and parse_error == p["parse_detail"] and p["result"] is None)
        elif p["status"] == "budget_blocked" and p["error_code"] == "input_limit":
            check(tag+":overflow reproduced without truncation", transport.legacy.count_prompt(messages)+64 > transport.LIMITS[arm][0] and p["result"] is None)
    historical = json.loads((run / "historical-files-before.json").read_text())
    changed = [p for p, sha in historical.items() if not (ROOT / p).is_file() or digest(ROOT / p) != sha]
    check("historical inputs and outputs unchanged", not changed)
    total = sum(e["usage"]["total_tokens"] for e in events if e["event_type"] == "settled")
    held = sum(e["reservation"]["total_tokens"] for e in events if e["event_type"] != "settled")
    check("token ceiling", total+held <= 2224320)
    check("request ceilings", len(events) <= 480 and sum(e["arm_id"] == "E-F1" for e in events) <= 120 and sum(e["arm_id"] == "E-A1" for e in events) <= 360)
    check("production and user files unchanged", git_state() == m["git_before"] and protected_snapshot() == m["protected_files_before"])
    scored = score_cases(refs, predictions)
    statistics = aggregate(scored)
    check("all planned conditions in denominator", all(g["n_planned"] == 120 for g in statistics["overall"]))
    verification = {"status": "passed" if all(c["passed"] for c in checks) else "failed",
                    "checks_passed": sum(c["passed"] for c in checks), "checks_failed": sum(not c["passed"] for c in checks),
                    "checks": checks, "historical_files_checked": len(historical), "historical_files_changed": changed,
                    "validated_at": now(), "no_score_threshold": True, "next_experiment_authorized": False}
    dump(run / "verification.json", verification)
    assert verification["status"] == "passed", "Verification failed; do not publish unverified summary"
    jsonl(run / "scores.jsonl", scored)
    subgroups = []
    for arm in ARMS:
        for dimension in ("stratum", "kind", "reference_label", "batch"):
            for value in sorted({r[dimension] for r in scored}, key=str):
                subgroups.append({"arm_id": arm, "dimension": dimension, "group": value,
                                  **totals([r for r in scored if r["arm_id"] == arm and r[dimension] == value])})
    result = {"experiment_id": "E01", "run_id": run.name, "integrity_passed": True,
              "stop_reason": finished["stop_reason"], **statistics, "subgroups": subgroups,
              "model_calls": len(events), "settled_tokens": total, "unknown_reserved_tokens": held,
              "prompt_tokens": sum(e["usage"]["prompt_tokens"] for e in events if e["event_type"] == "settled"),
              "completion_tokens": sum(e["usage"]["completion_tokens"] for e in events if e["event_type"] == "settled"),
              "elapsed_minutes": (datetime.fromisoformat(finished["ended_at"])-datetime.fromisoformat(m["started_at"])).total_seconds()/60,
              "historical_budget": m["historical_budget"], "manual_acceptance": "pending", "next_experiment_authorized": False,
              "limitations": ["受控适配器、单模型和一次生成；不是完整生产工作流。", "标签准确率不证明证据充分性。",
                              "主对比同时改变检索选择和推理步数，不能单独归因检索。", "输入超限、格式失败、待复核均留在120题分母。",
                              "置信区间仅反映公司抽样不确定性，不涵盖重复生成随机性。"]}
    dump(run / "results.json", result)
    fields = CONFIG["result_contract"]["summary_columns"]+["stratum"]
    with (run / "summary.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for g in statistics["overall"]+subgroups:
            for metric in ("claim_accuracy", "mean_tokens"):
                ci = g.get("intervals", {}).get(metric, {})
                writer.writerow({"experiment_id": "E01", "dataset": "FinDVer", "arm_id": g["arm_id"],
                    "metric_id": metric, "n_planned": g["n_planned"], "n_attempted": g["n_attempted"], "n_valid": g["n_valid"],
                    "n_unresolved": g["n_unresolved"], "numerator": g["correct"] if metric == "claim_accuracy" else g["tokens"],
                    "denominator": g["n_planned"], "value": g[metric], "lower": ci.get("lower"), "upper": ci.get("upper"),
                    "interval_type": ci.get("type", "not_computed_diagnostic_subgroup"), "unit": "proportion" if metric == "claim_accuracy" else "tokens/case",
                    "mean_tokens": g["mean_tokens"], "run_id": run.name,
                    "stratum": f'{g["dimension"]}:{g["group"]}' if "dimension" in g else "overall"})
    lines = ["# E01 财报主张核验结果", "", f"运行编号：`{run.name}`。120家公司、120题；3批各40题；IE/numeric × 支持/反驳四层各30题。",
             "模型：SiliconFlow Qwen/Qwen3.8-27B，temperature=0.2，top_p=0.95，关闭思考，单并发。沿用已验收校准方法与已冻结正式清单。", "",
             "| 方法 | 正确/计划 | Accuracy | 95%区间 | 有效二分类 | 待复核 | 执行状态 | Token/题 |", "|---|---:|---:|---|---:|---:|---|---:|"]
    for g in statistics["overall"]:
        ci = g["intervals"]["claim_accuracy"]
        interval_text = f'{ci["lower"]:.2%}–{ci["upper"]:.2%}' if ci["lower"] is not None else str(ci["reason"])
        lines.append(f'| {g["arm_id"]} | {g["correct"]}/120 | {g["claim_accuracy"]:.2%} | {interval_text} | {g["n_valid"]} | {g["review"]} | {json.dumps(g["status_counts"], ensure_ascii=False)} | {g["mean_tokens"]:.1f} |')
    lines += ["", "E-F1：BM25前5项全文，最多1次调用。E-A1：前12项预览中选证，累计至多5项全文、3次调用。Accuracy分母固定120；待复核、失败和预算阻断均不计正确。",
              "95%区间：四层内按公司配对bootstrap，2000次，seed=42。有效二分类表示交付合法支持/反驳判断，不代表判断正确。", "",
              "| 配对差值（E-A1−E-F1） | 实测差 | 95%区间 |", "|---|---:|---|"]
    for d in statistics["paired"]:
        lines.append(f'| {d["metric"]} | {d["difference"]:.6f} | {d["lower"]} 至 {d["upper"]}；{d["status"]} |')
    lines += ["", "| 分层 | 方法 | 正确/计划 | Accuracy |", "|---|---|---:|---:|"]
    for g in subgroups:
        if g["dimension"] == "stratum":
            lines.append(f'| {g["group"]} | {g["arm_id"]} | {g["correct"]}/{g["n_planned"]} | {g["claim_accuracy"]:.2%} |')
    lines += ["", f'模型请求 {len(events)} 次；已结算 {total:,} token（输入 {result["prompt_tokens"]:,}、输出 {result["completion_tokens"]:,}）；本轮未知预留 {held:,}。耗时 {result["elapsed_minutes"]:.2f} 分钟。',
              "历史已结算和未知预留单独记录于 results.json，未清除历史402请求的预留。",
              f'完整性检查 {verification["checks_passed"]} 项通过、0项失败；{len(historical)} 个历史文件未改变。',
              "", "证据ID匹配仅为诊断，不视为证据充分性。数值输出通过原文操作数与算式复算，也不自动证明科目、期间或语义论证正确。",
              "此比较不能将差异单独归因于检索组件；E08未启动。未经用户验收，不进入下一实验。", "",
              "逐例结果：predictions.jsonl；评分：scores.jsonl；分层与主结果：summary.csv/results.json；原始请求与响应：online_raw/；完整性：verification.json。", ""]
    (run / "results.md").write_text("\n".join(lines))
    m.update(ended_at=finished["ended_at"], git_after=git_state(), protected_files_after=protected_snapshot(),
             model_calls=len(events), settled_tokens=total, unknown_reserved_tokens=held,
             outputs_sha256={str(p.relative_to(run)): digest(p) for p in run.rglob("*") if p.is_file() and p.name != "manifest.json"})
    dump(run / "manifest.json", m)
    transition("needs_review" if finished["stop_reason"] else "awaiting_user_acceptance", run)
    print(json.dumps({"run_id": run.name, "groups": statistics["overall"], "paired": statistics["paired"],
                      "model_calls": len(events), "tokens": total, "verification": verification["status"]}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    finalize(parser.parse_args().run_dir.resolve())
