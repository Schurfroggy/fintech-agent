"""R00-pilot paired, offline scorer. Only this process receives the reference file."""

import argparse
import csv
import hashlib
import json
import os
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

LOCAL = Path(__file__).resolve().parents[1]
ARMS = ("R-U", "R-P")
K = ("protocol_version", "run_id", "exp_id", "case_id", "arm_id", "attempt")
METRICS = ("strict_accuracy", "numeric_coverage")
STATUS = {"completed", "partial", "not_run", "timeout", "invalid_output", "budget_blocked", "failed"}
COLUMNS = ("protocol_version", "run_id", "exp_id", "arm_id", "stratum", "metric_id", "n_planned",
           "n_attempted", "n_completed", "n_pending", "n_failed", "numerator", "denominator", "value", "unit")
UNITS = {"currency": ("currency", 0), "元": ("currency", 0), "千元": ("currency", 3),
         "万元": ("currency", 4), "百万元": ("currency", 6), "亿元": ("currency", 8),
         "shares": ("shares", 0), "股": ("shares", 0), "万股": ("shares", 4),
         "per_share": ("per_share", 0), "元/股": ("per_share", 0)}
REASONS = {"correct": "一致", "amount": "金额", "scale": "倍率或单位", "period": "期间",
           "currency": "币种", "scope": "合并口径", "mapping": "映射或多值冲突", "missing": "缺失"}
SCALE_FACTORS = frozenset(Decimal(10) ** n for n in (1, 2, 3, 4, 6, 8))


def read_jsonl(path):
    # Decimal strings are the wire format. Also retain any submitted JSON number losslessly.
    return [json.loads(line, parse_float=Decimal) for line in path.read_text(encoding="utf-8").splitlines()]


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def json_line(row):
    return json.dumps(row, ensure_ascii=False, allow_nan=False, default=str) + "\n"


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except InvalidOperation:
        return None


def unit(field):
    return UNITS.get(field.get("unit"), (None, 0))


def compare(target, fields):
    """Identify candidate rows using metadata only; never break a tie using the gold amount."""
    rows = [f for f in fields if f.get("concept") == target["concept"] and f.get("statement") == target["statement"]]
    if not rows:
        reason = "mapping" if any(f.get("concept") == target["concept"] for f in fields) else "missing"
        return 0, 0, [reason], []
    # A current-year row takes precedence over comparative rows, even when its value is null.
    aligned = [r for r in rows if r.get("period") == target["period"]]
    if aligned:
        rows = aligned
    scoped = [r for r in rows if r.get("scope") == target["scope"]]
    if scoped:
        rows = scoped
    denominated = [r for r in rows if r.get("currency") == target["currency"] and unit(r)[0] == target["unit"]]
    if denominated:
        rows = denominated
    observed = [r for r in rows if number(r.get("value")) is not None]
    if not observed:
        return 0, 0, ["missing"], rows
    reasons = []
    for prop in ("period", "scope", "currency"):
        if any(r.get(prop) != target[prop] for r in observed):
            reasons.append(prop)
    if any(unit(r)[0] != target["unit"] for r in observed):
        reasons.append("scale")
    if reasons:
        return 0, 1, reasons, observed
    # Fractions preserve arbitrary decimal monetary precision across scale conversion.
    vals = {Fraction(number(r["value"])) * 10 ** unit(r)[1] for r in observed}
    if len(vals) > 1:
        return 0, 1, ["mapping"], observed
    value = vals.pop()
    gold = Fraction(Decimal(target["value_base"]))
    if value == gold:
        return 1, 1, ["correct"], observed
    is_scaled = value != 0 and gold != 0 and (value / gold in SCALE_FACTORS or gold / value in SCALE_FACTORS)
    return 0, 1, ["scale" if is_scaled else "amount"], observed


def render_ratio(value):
    if value.denominator == 1:
        return str(value.numerator)
    return format(Decimal(value.numerator) / Decimal(value.denominator), ".14g")


def read_inputs(run, reference):
    cases = read_jsonl(run / "cases.jsonl")
    ids = [c["case_id"] for c in cases]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("Expected a nonempty roster with distinct case IDs")
    targets = defaultdict(dict)
    for line, g in enumerate(read_jsonl(reference), 1):
        cid = g["case_id"]
        ident = f"{g['statement']}/{g['concept']}"
        if (cid not in ids or ident in targets[cid] or number(g["value_base"]) is None
                or g["unit"] not in {"currency", "shares", "per_share"}
                or g.get("currency") != (None if g["unit"] == "shares" else "CNY")
                or g.get("scope") != "consolidated"):
            raise ValueError(f"Invalid or duplicated frozen target at reference line {line}")
        end, start = g["period_end"], g.get("period_start")
        if (end != "2023-12-31" or start not in (None, "2023-01-01")
                or g["period"] != (f"{start}/{end}" if start else end)):
            raise ValueError(f"Inconsistent frozen FY2023 period at reference line {line}")
        targets[cid][ident] = (g, line)

    predictions = {}
    for line, p in enumerate(read_jsonl(run / "predictions.jsonl"), 1):
        key = (p["case_id"], p["arm_id"], p["attempt"])
        if (p["case_id"] not in ids or p["arm_id"] not in ARMS or key in predictions
                or type(p["attempt"]) is not int or p["attempt"] < 1 or p["status"] not in STATUS):
            raise ValueError(f"Invalid or duplicated prediction at line {line}")
        if p["status"] in {"completed", "partial"} and not isinstance(p["result"], list):
            raise ValueError(f"Completed/partial prediction needs a field array at line {line}")
        if p["result"] is not None and (not isinstance(p["result"], list) or
                any(not isinstance(f, dict) for f in p["result"])):
            raise ValueError(f"Invalid field array at line {line}")
        predictions[key] = (p, line)
    if any((cid, arm, 1) not in predictions for cid in ids for arm in ARMS):
        raise ValueError("Each frozen case needs attempt 1 from each arm, including explicit failure records")
    contexts = {(p["protocol_version"], p["run_id"], p["exp_id"]) for p, _ in predictions.values()}
    if len(contexts) != 1 or next(iter(contexts))[2] != "R00-pilot":
        raise ValueError("Prediction rows must share one R00-pilot run and protocol version")
    for case in cases:
        cid = case["case_id"]
        inputs = [predictions[cid, arm, 1][0]["input_sha256"] for arm in ARMS]
        # Different JSON prompt/config fingerprints are a separate quantity from the PDF digest.
        if case.get("pdf_sha256") and any(x != case["pdf_sha256"] for x in inputs):
            raise ValueError(f"PDF hash mismatch between roster and arm for {cid}")
        if any(g["issuer_id"] != case["issuer_id"] for g, _ in targets[cid].values()):
            raise ValueError(f"Reference issuer mismatch for {cid}")
    return ids, targets, predictions, next(iter(contexts))


def score(run, reference, staging):
    ids, targets, predictions, context = read_inputs(run, reference)
    version, run_id, experiment = context
    ref_hash = sha(reference)
    primary = {}
    counts = {}
    with (staging / "scores.jsonl").open("x", encoding="utf-8") as scores:
        for (cid, arm, attempt), (p, line) in predictions.items():
            is_readable = p["status"] in {"completed", "partial"}
            correct = answered = 0
            for target_id, (g, ref_line) in targets[cid].items():
                hit, present, reasons, rows = compare(g, p["result"] if is_readable else [])
                correct += hit
                answered += present
                if attempt == 1:
                    primary[cid, arm, target_id] = {"correct": hit, "answered": present, "reasons": reasons,
                        "status": p["status"], "candidates": rows}
                for metric, flag in zip(METRICS, (hit, present)):
                    row = {k: p[k] for k in K}
                    row.update(metric_id=metric, target_id=target_id, reference_version=ref_hash,
                        reference_line=ref_line, prediction_ref=f"predictions.jsonl#L{line}",
                        score=flag, numerator=flag, denominator=1, unit="field", status="scored",
                        reason_codes=reasons, reason=", ".join(REASONS[r] for r in reasons),
                        execution_status=p["status"], adjudication_ref=None)
                    scores.write(json_line(row))
            if attempt == 1:
                counts[cid, arm] = (correct, answered, len(targets[cid]))

    with (staging / "diffs.jsonl").open("x", encoding="utf-8") as diffs:
        for cid in ids:
            for name, (g, ref_line) in targets[cid].items():
                upstream, reader = [primary[cid, arm, name] for arm in ARMS]
                diffs.write(json_line({"run_id": run_id, "case_id": cid, "target_id": name,
                    "reference_line": ref_line, "reference_value": g["value_base"], "reference_unit": g["unit"],
                    "R-U": upstream, "R-P": reader, "accuracy_delta_RP_minus_RU": reader["correct"] - upstream["correct"]}))

    common = {"protocol_version": version, "run_id": run_id, "exp_id": experiment}
    with (staging / "summary.csv").open("x", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=COLUMNS)
        writer.writeheader()
        for arm in ARMS:
            strata = [(c, [c]) for c in ids] + [("all", ids), ("company_macro", ids)]
            for stratum, subset in strata:
                statuses = [predictions[c, arm, 1][0]["status"] for c in subset]
                completed = sum(s in {"completed", "partial"} for s in statuses)
                pending = statuses.count("not_run")
                failed = len(subset) - completed - pending
                for col, metric in enumerate(METRICS):
                    totals = [counts[c, arm] for c in subset]
                    if stratum == "company_macro":
                        ratios = [Fraction(t[col], t[2]) for t in totals if t[2]]
                        numerator, denominator = sum(ratios, Fraction()), len(ratios)
                        label = "company"
                    else:
                        numerator, denominator = Fraction(sum(t[col] for t in totals)), sum(t[2] for t in totals)
                        label = "field"
                    writer.writerow({**common, "arm_id": arm, "stratum": stratum, "metric_id": metric,
                        "n_planned": len(subset), "n_attempted": len(subset) - pending,
                        "n_completed": completed, "n_pending": pending, "n_failed": failed,
                        "numerator": render_ratio(numerator), "denominator": denominator,
                        "value": render_ratio(numerator / denominator) if denominator else "null", "unit": label})

    write_report(staging, run, reference, ids, counts, primary, predictions, common)


def write_report(staging, run, reference, ids, counts, primary, predictions, common):
    request_file = run / "requests.jsonl"
    if not request_file.is_file() or request_file.stat().st_size:
        raise ValueError("R00 requires a present, empty request ledger")
    run_rel = run.relative_to(LOCAL.parent)
    ref_rel = reference.relative_to(LOCAL.parent)
    run_id = common["run_id"]
    lines = [f"# R00-pilot 财报字段配对评测", "",
        f"运行编号 `{run_id}`，规约 `{common['protocol_version']}`。FinAR-Bench 开发集以公司为抽样单位，"
        f"本次冻结 {len(ids)} 家。R-U 为上游确定性读取器，R-P 为本分支 Reader。两组处理同一份 FY2023 三表 PDF。"
        "数据与代码版本、抽样排除及命令见冻结清单和本次 manifest.json。", "",
        "## 字段结果", "", "| 公司 | 方法 | 正确 / 适用 | 非空 / 适用 | 执行状态 |",
        "|---|---|---:|---:|---|"]
    for cid in ids:
        for arm in ARMS:
            correct, answered, total = counts[cid, arm]
            p = predictions[cid, arm, 1][0]
            lines.append(f"| {cid} | {arm} | {correct}/{total} | {answered}/{total} | {p['status']} |")
    lines.extend(["", "| 方法 | 正确字段 / 全部字段 | 非空字段 / 全部字段 | 公司宏平均正确率 | 公司宏平均覆盖率 |",
                  "|---|---:|---:|---:|---:|"])
    for arm in ARMS:
        cts = [counts[c, arm] for c in ids]
        total = sum(t[2] for t in cts)
        display = []
        for j in (0, 1):
            ratios = [Fraction(t[j], t[2]) for t in cts if t[2]]
            display.append(f"{float(sum(ratios) / len(ratios)):.2%}（{len(ratios)} 家）" if ratios else "无适用字段")
        lines.append(f"| {arm} | {sum(t[0] for t in cts)}/{total} | {sum(t[1] for t in cts)}/{total} | {' | '.join(display)} |")
    lines.extend(["", "## 成对差异与归因", "", "| 公司 | 两者正确 | 仅 R-U 正确 | 仅 R-P 正确 | 两者均未正确 |",
                  "|---|---:|---:|---:|---:|"])
    for cid in ids:
        names = [n for c, a, n in primary if c == cid and a == ARMS[0]]
        joint = Counter((primary[cid, "R-U", n]["correct"], primary[cid, "R-P", n]["correct"]) for n in names)
        lines.append(f"| {cid} | {joint[1, 1]} | {joint[1, 0]} | {joint[0, 1]} | {joint[0, 0]} |")
    for arm in ARMS:
        reasons = Counter(r for (_, a, _), d in primary.items() if a == arm for r in d["reasons"] if r != "correct")
        why = "，".join(f"{REASONS[k]} {n}" for k, n in sorted(reasons.items())) or "0"
        lines.extend(["", f"{arm} 错误标签计数为 {why}。"])
    lines.extend(["", "diffs.jsonl 保留每个适用字段的两臂原始候选、参考金额、判定和原因。多个元数据错误可以同时出现，标签计数可超过出错字段数。", "",
        "## 评分、资源与限制", "",
        "每个公司、报表和标准科目最多有一个冻结目标。当前期间、目标口径和币种单位依次用于选择候选，全程不以参考金额选行。"
        "期间含起止日期。对于时点科目仅使用期末。币种、合并范围、计量单位类型和期间均须对齐。金额以精确十进制转换为基本单位，"
        "按严格相等计分。相同元数据下的重复同值可合并，多个不同值归入映射冲突。金额存在预设十进制倍数关系时标为倍率特征，具体成因仍需核查。", "",
        "每股金额保留其币种。两臂先取原生逐字段币种，缺失时才取该报表已声明的币种。两处均缺失则保留空值并按币种不符计分。"
        "提取程序和评分器均不使用参考答案补全预测币种。", "",
        "参考值保留 FinAR 开发集的展示精度。diffs.jsonl 的 reference_line 可定位 facts.jsonl，"
        "其中 source 记录 dev.txt 的行号、表格行、表名、项目名和列名。冻结时的 source_checks.jsonl 记录原 PDF 页码、"
        "表头单位及每股收益核对。" +
        ("安阳钢铁基本及稀释每股收益在 PDF 为 −0.541，基准为 −0.54，仍保留在严格比较分母中。"
         if "finar-dev-600569-fy2023" in ids else "") +
        "基准编码为零的部分项目在原件也可能为空白，故本轮正确率衡量与冻结参考值的一致性。", "",
        "非空字段指对应报表和科目下可解析的数值，含零、错误金额和元数据有误的数值。遗漏、无法解析、整例失败均计入全部适用字段分母。"
        "两组主表采用首次尝试。宏平均将有适用字段的各公司等权；分母为零时标记 null。", "",
        f"两组为离线条件，请求账本记录 0 次请求，输入和输出 token 均为 0。"
        "只评价冻结的 FY2023 共同字段。小样本不能支持总体排名或显著性结论。FinAR-Bench 论文的多年度修订 RMS 与本文严格字段正确率口径不同。", "",
        "## 复算", "", "在仓库根目录执行以下命令。复算时请使用仅含同一批原始输入记录的新运行目录。", "",
        "```sh", f".venv/bin/python -B local-experiments/src/score_r00.py --run-dir {run_rel} --reference {ref_rel}",
        "```", "", "输入为 cases.jsonl、predictions.jsonl、requests.jsonl 和冻结参考文件。"
        f"参考 SHA-256 为 `{sha(reference)}`，评分器 SHA-256 为 `{sha(Path(__file__))}`。", ""])
    (staging / "report.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    args = parser.parse_args()
    run, reference = args.run_dir.resolve(strict=True), args.reference.resolve(strict=True)
    if LOCAL not in run.parents or LOCAL not in reference.parents:
        parser.error("Inputs and outputs must be within local-experiments")
    names = ("scores.jsonl", "diffs.jsonl", "summary.csv", "report.md")
    if any((run / n).exists() for n in names):
        raise FileExistsError("Scored outputs already exist; use a new run directory for a replay")
    with TemporaryDirectory(prefix=".r00-score-", dir=run) as tmp:
        staging = Path(tmp)
        score(run, reference, staging)
        for name in names:
            os.link(staging / name, run / name)


if __name__ == "__main__":
    main()
