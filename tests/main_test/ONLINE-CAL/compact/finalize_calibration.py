"""Recompute calibration integrity and costs, then stop for manual review."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path

from online_common import (ROOT, LOCAL, CONFIG, PROTOCOL, append, digest, dump, fingerprint,
                           git_state, jsonl, now, protected_snapshot, rows, transition, verify_frozen)
import methods
import transport
import n01_online as legacy


def finalize(run):
    manifest = verify_frozen(run)
    finished = json.loads((run / "execution.finished.json").read_text())
    predictions = rows(run / "predictions.jsonl")
    cases = rows(run / "cases.jsonl")
    case_map = {c["case_id"]: c for c in cases}
    expected = {(c["case_id"], a) for c in cases for a in c["arm_ids"]}
    events = [e for e in transport.history() if e["run_id"] == run.name]
    checks = []

    def check(name, passed):
        checks.append({"name": name, "passed": bool(passed)})

    check("four development cases only", len(cases) == 4 and all(c["split"] == "previously_seen_development" for c in cases))
    check("ten unique condition outcomes", len(predictions) == len(expected) == 10 and
          {(p["case_id"], p["arm_id"]) for p in predictions} == expected)
    check("request count at most 12", len(events) <= 12)
    check("no formal requests", all(e["experiment_id"] == "ONLINE-CAL" and e["case_id"] in case_map for e in events))
    total, held = 0, 0
    for e in events:
        label = e["request_id"]
        body = json.loads((run / e["request_path"]).read_text())
        check(label + ":request hash", fingerprint(body) == e["input_sha256"])
        check(label + ":local count", legacy.count_prompt(body["messages"]) == e["counted_prompt_tokens"])
        check(label + ":nonthinking mode", body["enable_thinking"] is False and body["stream"] is False)
        check(label + ":model and parameters", body["model"] == CONFIG["model"]["model"] and body["temperature"] == 0.2 and body["top_p"] == 0.95)
        check(label + ":complete input cap", e["counted_prompt_tokens"] + 64 <= transport.LIMITS[e["arm_id"]][0])
        if e["event_type"] == "settled":
            native = json.loads((run / e["response_path"]).read_text())
            usage = native["usage"]
            check(label + ":raw usage agrees", usage == e["usage"] and usage["prompt_tokens"] + usage["completion_tokens"] == usage["total_tokens"])
            check(label + ":bounded usage", all(usage[k] <= e["reservation"][k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")))
            check(label + ":returned model", native["model"] == CONFIG["model"]["model"])
            total += usage["total_tokens"]
        else:
            held += e["reservation"]["total_tokens"]
            check(label + ":unknown is preserved", e["event_type"] == "usage_unknown" and e["usage"] is None)
    check("calibration tokens plus reserves bounded", total + held <= 53992)
    for p in predictions:
        case, arm = case_map[p["case_id"]], p["arm_id"]
        label = case["case_id"] + ":" + arm
        own = [e for e in events if e["case_id"] == case["case_id"] and e["arm_id"] == arm]
        check(label + ":case identity", p["run_id"] == run.name and p["input_sha256"] == case["visible_sha256"] and p["issuer_id"] == case["issuer_id"])
        check(label + ":calls and tokens", p["model_calls"] == len(own) and p["tokens"] == sum(e["usage"]["total_tokens"] for e in own if e["event_type"] == "settled"))
        check(label + ":no duplicate steps", sorted(e["step"] for e in own) == list(range(1, len(own) + 1)))
        visible = json.loads((ROOT / case["visible_path"]).read_text())
        if arm == "N-E":
            check(label + ":rule recomputation", p["result"] == methods.numerical.rule_arm(visible)["result"] and not own)
        if arm == "E-A1" and p.get("raw_output_path"):
            trace = json.loads((run / p["raw_output_path"]).read_text())
            opened = []
            for step in trace["steps"]:
                check(label + f':step-{step["step"]}:read provenance', step["shown_ids"] == opened)
                new = step.get("opened_ids", [])
                check(label + f':step-{step["step"]}:open cap', len(new) <= 3 and not set(new) & set(opened))
                opened.extend(new)
            check(label + ":five full sources", len(opened) <= 5 and len(set(opened)) == len(opened))
            if p["result"]:
                check(label + ":citations are opened sources", set(p["result"]["evidence_ids"]) <= set(opened))
    formal = json.loads((run / "formal-freeze/freeze.json").read_text())
    for path, sha in formal["files_sha256"].items():
        check("formal frozen file:" + path, digest(ROOT / path) == sha)
    ns = rows(run / "formal-freeze/N01/cases.jsonl")
    es = rows(run / "formal-freeze/E01/cases.jsonl")
    ab = rows(run / "formal-freeze/E01/E08-preselected.jsonl")
    nrefs = rows(run / "formal-freeze/N01/reference.jsonl")
    erefs = rows(run / "formal-freeze/E01/reference.jsonl")
    check("N01 formal size and quotas", len(ns) == 60 and Counter(r["stratum"] for r in nrefs) == {"clean": 30, "AE": 6, "CL": 12, "YOY": 9, "MR": 3})
    excluded_n = json.loads((run / "formal-freeze/N01/sampling.json").read_text())["excluded_issuers"]
    check("N01 excludes pilot companies", not set(excluded_n) & {c["issuer_id"] for c in ns})
    check("E01 size unique companies quotas", len(es) == len({r["issuer_id"] for r in es}) == 120 and
          Counter(r["stratum"] for r in erefs) == {"ie_false": 30, "ie_true": 30, "numeric_false": 30, "numeric_true": 30})
    excluded_e = json.loads((run / "formal-freeze/E01/sampling.json").read_text())["excluded_development_ciks"]
    check("E01 excludes all testmini companies", not set(excluded_e) & {c["issuer_id"] for c in es})
    check("E08 preselected paired subset", len(ab) == len({r["case_id"] for r in ab}) == 24 and
          {r["case_id"] for r in ab} <= {r["case_id"] for r in es})
    old_review = json.loads((run / "historical-ledger-review.json").read_text())
    check("historical reservation retained", old_review["unknown_reservation_tokens"] == 6884)
    check("old ledgers unchanged", all(digest(ROOT / p) == h for p, h in old_review["ledger_sha256"].items()))
    check("source and user changes preserved", git_state() == manifest["git_before"] and protected_snapshot() == manifest["protected_files_before"])
    integrity = all(c["passed"] for c in checks)
    gate = (integrity and not finished["stop_reason"] and not held
            and all(p["status"] == "completed" for p in predictions)
            and all(e["status"] == "completed" and not e["contract_violations"] for e in events))
    verification = {"status": "passed" if integrity else "failed", "checks_passed": sum(c["passed"] for c in checks),
                    "checks_failed": sum(not c["passed"] for c in checks), "checks": checks,
                    "calibration_gate_passed": gate, "not_equivalent_to_user_acceptance": True,
                    "validated_at": now(), "next_experiment_authorized": False}
    dump(run / "verification.json", verification)
    grouped = []
    scores = []
    for arm in ("N-E", "N-L", "N-H", "E-F1", "E-A1"):
        pp = [p for p in predictions if p["arm_id"] == arm]
        for p in pp:
            scores.append({**{k: p[k] for k in ("protocol_version", "run_id", "experiment_id", "case_id", "issuer_id", "arm_id", "attempt")},
                           "metric_id": "output_contract_valid", "score": int(p["status"] == "completed"),
                           "numerator": int(p["status"] == "completed"), "denominator": 1,
                           "status": "scored", "reference": "frozen output contract; not a performance label"})
        grouped.append({"arm_id": arm, "planned": 2, "valid": sum(p["status"] == "completed" for p in pp),
                        "model_calls": sum(p["model_calls"] for p in pp), "tokens": sum(p["tokens"] for p in pp),
                        "status_counts": dict(Counter(p["status"] for p in pp))})
    jsonl(run / "scores.jsonl", scores)
    fields = ["experiment_id", "dataset", "arm_id", "metric_id", "n_planned", "n_attempted", "n_valid", "n_unresolved",
              "numerator", "denominator", "value", "lower", "upper", "interval_type", "unit", "mean_tokens", "run_id"]
    with (run / "summary.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for group in grouped:
            pp = [p for p in predictions if p["arm_id"] == group["arm_id"]]
            writer.writerow({"experiment_id": "ONLINE-CAL", "dataset": "FinVerBench development" if group["arm_id"].startswith("N-") else "FinDVer testmini",
                             "arm_id": group["arm_id"], "metric_id": "output_contract_valid", "n_planned": 2,
                             "n_attempted": sum(p["status"] != "not_run" for p in pp), "n_valid": group["valid"], "n_unresolved": 2-group["valid"],
                             "numerator": group["valid"], "denominator": 2, "value": group["valid"] / 2,
                             "lower": None, "upper": None, "interval_type": "not_applicable_development_calibration",
                             "unit": "proportion", "mean_tokens": group["tokens"] / 2, "run_id": run.name})
    result = {"experiment_id": "ONLINE-CAL", "run_id": run.name, "gate_passed": gate,
              "integrity_passed": integrity, "stop_reason": finished["stop_reason"], "groups": grouped,
              "model_calls": len(events), "settled_tokens": total, "unknown_reserved_tokens": held,
              "historical_unknown_reserved_tokens": 6884, "formal_samples_frozen": {"N01": 60, "E01": 120, "E08": 24},
              "formal_predictions_started": False, "next_experiment_authorized": False}
    dump(run / "results.json", result)
    lines = ["# ONLINE-CAL 在线预检与开发校准", "", "本轮仅为开发校准，不计入正式测试性能；2个数值案例、2个文本案例，共10个方法条件。", "",
             "| 方法 | 格式及执行有效/计划 | 模型请求数 | 已结算 Token |", "| --- | ---: | ---: | ---: |"]
    for g in grouped:
        lines.append(f'| {g["arm_id"]} | {g["valid"]}/2 | {g["model_calls"]} | {g["tokens"]} |')
    lines += ["", f"校准技术门槛：{'通过' if gate else '未通过'}。记录完整性：{verification['checks_passed']}项通过、{verification['checks_failed']}项失败。",
              f"本轮已结算 {total} Token，未知用量保守预留 {held} Token；旧账本另外保留 6884 Token 未知预留，不视为已结算费用。",
              f"停止原因：{finished['stop_reason'] or '无'}。", "",
              "方法说明：N-E为确定性规则；N-L为模型直接判断；N-H为模型结合规则发现；E-F1为固定检索一次判断；E-A1为自适应选证核验。有效表示满足执行及输出契约，不代表判断正确或证据充分。",
              "数值主张的操作数须出现在引用原文，算式须可独立复算。此项校验不证明选择的科目、期间及论证充分性正确。",
              "后续正式样本清单已冻结：N01 60例、E01 120题、E08 24题；正式推理未开始。任何方法修订须保留本次校准并重新冻结版本。",
              "用户验收：待确认。下一实验未获自动授权。", ""]
    (run / "results.md").write_text("\n".join(lines))
    manifest.update(ended_at=now(), protected_files_after=protected_snapshot(), git_after=git_state(),
                    model_calls=len(events), settled_tokens=total, unknown_reserved_tokens=held,
                    calibration_gate_passed=gate, manual_acceptance="pending", next_experiment_started=False,
                    outputs_sha256={p.name: digest(p) for p in run.iterdir() if p.is_file() and p.name != "manifest.started.json"})
    dump(run / "manifest.json", manifest)
    transition("awaiting_user_acceptance" if gate else "needs_review", run)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    finalize(parser.parse_args().run_dir.resolve())
