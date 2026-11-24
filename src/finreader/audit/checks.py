"""Deterministic comparisons used by both the audit workflow and the planner."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from .filing import Filing, decimal_token
from .models import Cell, Claim, DraftPlan, Finding
from .sec_filing import SecHtmlFiling

STATEMENTS = {
    "balance_sheet": "资产负债表",
    "income_statement": "利润表",
    "cash_flow_statement": "现金流量表",
}
LABELS = {
    "total_assets": "资产总计",
    "total_current_assets": "流动资产合计",
    "total_liabilities": "负债合计",
    "total_equity": "所有者权益合计",
    "total_liabilities_and_equity": "负债和所有者权益总计",
    "revenue": "营业总收入",
    "operating_revenue": "营业收入",
    "cost_of_revenue": "营业成本",
    "gross_profit": "毛利",
    "operating_income": "营业利润",
    "net_income": "净利润",
    "net_income_attributable_to_parent": "归母净利润",
    "net_cash_from_operating_activities": "经营活动现金流量净额",
    "net_cash_from_investing_activities": "投资活动现金流量净额",
    "net_cash_from_financing_activities": "筹资活动现金流量净额",
    "net_change_in_cash": "现金及现金等价物净增加额",
    "cash_beginning_of_period": "期初现金及现金等价物余额",
    "cash_end_of_period": "期末现金及现金等价物余额",
    "earnings_per_share_basic": "基本每股收益",
    "earnings_per_share_diluted": "稀释每股收益",
}
_COMPETING_LABELS = {
    "cost_of_revenue": {"营业总成本"},
    "total_equity": {"归属于母公司所有者权益合计", "归属于母公司股东权益合计", "归属于母公司所有者权益"},
}

_CORE = {
    "balance_sheet": ("total_assets", "total_liabilities", "total_equity"),
    "income_statement": ("operating_revenue", "revenue", "net_income", "net_income_attributable_to_parent"),
    "cash_flow_statement": (
        "net_cash_from_operating_activities", "net_cash_from_investing_activities",
        "net_cash_from_financing_activities", "cash_end_of_period",
    ),
}
_GROWTH = {"operating_revenue", "revenue", "net_income", "net_income_attributable_to_parent",
           "net_cash_from_operating_activities"}


def year_of(fact: dict) -> int:
    return date.fromisoformat(fact["period_end"]).year


def numeric_value(fact: dict) -> Decimal | None:
    if fact.get("value_status") != "present" or fact.get("value") is None:
        return None
    amount = Decimal(fact["value"])
    return amount if amount.is_finite() else None


def fact_label(fact: dict) -> str:
    return LABELS.get(fact.get("canonical_name"), fact.get("original_name") or fact["fact_id"])


def collect_facts(reader: dict) -> dict[str, dict]:
    facts = {}
    for statement in reader["report"]["statements"]:
        for fact in statement["facts"]:
            key = fact["fact_id"]
            if key in facts:
                raise ValueError(f"ReaderResult 的 fact_id 重复，无法唯一引用 {key}")
            facts[key] = fact
    return facts


def primary_facts(facts: dict[str, dict]) -> list[dict]:
    return [f for f in facts.values() if not f.get("is_comparative") and numeric_value(f) is not None]


def default_plan(facts: dict[str, dict]) -> DraftPlan | None:
    primary = primary_facts(facts)
    selected = []
    for statement, concepts in _CORE.items():
        available = [f for f in primary if f["statement"] == statement]
        preferred = [f["fact_id"] for concept in concepts for f in available if f.get("canonical_name") == concept]
        selected.extend(preferred[:3] or [f["fact_id"] for f in available[:1]])
    if not selected:
        return None
    growth = [key for key in selected if facts[key].get("canonical_name") in _GROWTH][:1]
    return DraftPlan(amounts=selected, growth=growth)


def growth_rate(current: Decimal, previous: Decimal) -> Decimal | None:
    if previous <= 0:
        return None
    return ((current - previous) * 100 / previous).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _prior_reader_value(fact: dict, facts: dict[str, dict]) -> Decimal | None:
    keys = ("statement", "canonical_name", "consolidation_scope", "unit", "currency", "dimensions")
    values = {
        value for previous in facts.values()
        if year_of(previous) == year_of(fact) - 1
        and all(previous.get(key) == fact.get(key) for key in keys)
        and (value := numeric_value(previous)) is not None
    }
    return next(iter(values)) if len(values) == 1 else None


def make_claims(plan: DraftPlan, facts: dict[str, dict]) -> list[Claim]:
    if len(set(plan.amounts)) != len(plan.amounts) or len(set(plan.growth)) != len(plan.growth):
        raise ValueError("金额或同比项目存在重复 fact_id")
    for key in (*plan.amounts, *plan.growth):
        if key not in facts or numeric_value(facts[key]) is None or facts[key].get("is_comparative"):
            raise ValueError("分析主张必须引用现有本期有值的 fact_id")
    available = {f["statement"] for f in primary_facts(facts)}
    selected = {facts[key]["statement"] for key in plan.amounts}
    if available - selected:
        raise ValueError("金额主张需覆盖 Reader 已读到的每张报表")
    claims = []

    for key in plan.amounts:
        claims.append(Claim(f"C{len(claims)+1:03}", "amount", key, numeric_value(facts[key])))
    for key in plan.growth:
        fact = facts[key]
        if fact.get("canonical_name") not in _GROWTH or fact.get("unit") != "currency":
            raise ValueError("同比只支持标准收入、利润和经营现金流科目")
        previous = _prior_reader_value(fact, facts)
        current = numeric_value(fact)
        value = growth_rate(current, previous) if current is not None and previous is not None else None
        claims.append(Claim(f"C{len(claims)+1:03}", "growth", key, value))
    for narrative in plan.narratives:
        if "\n" in narrative.text:
            raise ValueError("文字主张每项填写一个句子")
        claims.append(Claim(f"C{len(claims)+1:03}", "narrative", text=narrative.text, query=narrative.query))
    return claims


def _unique(candidates: list[Cell]) -> Cell | None:
    distinct = {
        (c.label, c.value, c.currency, c.unit, c.scale, c.period_start, c.period_end)
        for c in candidates
    }
    return candidates[0] if len(distinct) == 1 else None


def reader_basis(filing: Filing | SecHtmlFiling, cell: Cell) -> tuple[Decimal, int]:
    scale = filing.normalized_reader_scale
    return (cell.printed, cell.scale) if scale is None else (cell.value / scale, scale)


def reader_currency(cell: Cell, fact: dict) -> str | None:
    if cell.unit == "currency":
        return cell.currency
    if cell.unit == fact.get("unit") == "per_share" and fact.get("currency"):
        return cell.currency or fact["currency"]
    return None


def disclosed_period(filing: Filing | SecHtmlFiling, cell: Cell) -> tuple[str, str | None, str | None]:
    end = cell.period_end or filing.fiscal_ends.get(cell.year)
    if cell.statement == "balance_sheet":
        return "instant", None, end
    start = cell.period_start
    if start is None and (previous_end := filing.fiscal_ends.get(cell.year - 1)):
        start = (date.fromisoformat(previous_end) + timedelta(days=1)).isoformat()
    return "duration", start, end


def check_fact(filing: Filing | SecHtmlFiling, fact: dict) -> tuple[Finding, Cell | None]:
    amount = numeric_value(fact)
    fact_year = year_of(fact)
    if filing.year is None and not fact.get("is_comparative"):
        return Finding("review", "原件封面的报告年度未能确认", original=amount), None

    expected_year = fact_year if fact.get("is_comparative") else filing.year
    if fact.get("dimensions"):
        return Finding("review", "原件主表无法独立确认该带维度事实的口径", original=amount), None
    candidates = filing.matching_cells(fact, expected_year)
    cell = _unique(candidates)
    if cell is None:
        reason = "原件同口径单元格有多个候选值" if candidates else "全文未找到同科目、同期间及合并口径的主表单元格"
        return Finding("review", reason, tuple(c.evidence for c in candidates[:4]), original=amount), None

    evidence = (cell.evidence,)
    if not fact.get("canonical_name"):
        return Finding("review", "原件可定位，Reader 科目尚未映射", evidence, original=amount), None
    if cell.scope == "unknown":
        return Finding("review", "原件主表的合并口径未能确认", evidence, original=amount), None
    if cell.unit == "currency" and cell.currency is None:
        return Finding("review", "原件披露币种未能确认", evidence, original=amount), None

    problems = []
    if expected_year != fact_year:
        problems.append(f"本期年度为 {expected_year}，Reader 记录为 {fact_year}")
    period_type, period_start, disclosed_end = disclosed_period(filing, cell)
    if disclosed_end and disclosed_end != fact["period_end"]:
        problems.append(f"期末应为 {disclosed_end}，Reader 记录为 {fact['period_end']}")
    if period_type != fact.get("period_type"):
        problems.append(f"原件期间类型为 {period_type}")
    if period_type == "instant" and fact.get("period_start") is not None:
        problems.append("时点值未披露报告期起始日")
    if period_start and period_start != fact.get("period_start"):
        problems.append(f"报告期起始应为 {period_start}，Reader 记录为 {fact.get('period_start')}")
    if disclosed_end and fact.get("fiscal_year") not in {None, cell.year}:
        problems.append(f"原件报告年度为 {cell.year}，Reader 记录为 {fact['fiscal_year']}")
    if cell.unit != fact.get("unit") or reader_currency(cell, fact) != fact.get("currency"):
        problems.append("单位或币种与原件不一致")
    expected_raw, expected_scale = reader_basis(filing, cell)
    if expected_scale != fact.get("scale"):
        if filing.normalized_reader_scale is None:
            problems.append(f"原件倍率为 {cell.scale}，Reader 为 {fact.get('scale')}")
        else:
            problems.append(f"Reader 应记录基础单位倍率 {expected_scale}，实际为 {fact.get('scale')}")
    if amount is None:
        problems.append(f"原件有值，Reader 的值状态为 {fact.get('value_status')}")
    else:
        reported_raw = fact.get("raw_value")
        if (
            reported_raw is None or Decimal(reported_raw) != expected_raw
            or decimal_token(fact.get("raw_value_text", "")) != expected_raw
        ):
            problems.append("Reader 原始数值或其文本与原件换算结果不一致")
    if amount is not None and amount != cell.value:
        problems.append("标准金额与原件不一致")
        other_labels = _COMPETING_LABELS.get(fact.get("canonical_name"), set())
        competing = next((
            other for other in filing.cells if other.statement == cell.statement
            and other.scope == cell.scope and other.year == cell.year and other.currency == cell.currency
            and other.label in other_labels and other.value == amount
        ), None)
        if competing is not None:
            problems.append(f"抽取值与原件另一科目「{competing.label}」相同")
            evidence += (competing.evidence,)
    if problems:
        delta = cell.value - amount if amount is not None and (
            cell.unit == fact.get("unit") and (cell.unit != "currency" or cell.currency == fact.get("currency"))
        ) else None
        return Finding("difference", "。".join(problems), evidence, amount, cell.value, delta), cell
    return Finding("verified", "科目、金额、期间、单位及列的口径一致", evidence, amount, cell.value), cell


def check_claim(claim: Claim, fact: dict, filing: Filing | SecHtmlFiling, finding: Finding, cell: Cell | None) -> Finding:
    if claim.kind == "amount":
        return finding
    if cell is None or cell.currency is None:
        return Finding("review", "同比的本期金额或币种缺少同口径原件证据", finding.evidence, original=claim.value)

    prior = _unique(filing.matching_cells(fact, cell.year - 1))
    if prior is None or prior.unit != cell.unit or prior.currency != cell.currency:
        return Finding("review", "未找到上期同口径原件列", (cell.evidence,), original=claim.value)
    evidence = (cell.evidence, prior.evidence)
    rate = growth_rate(cell.value, prior.value)
    if rate is None:
        return Finding("review", "上期值小于等于零，需要人工确认增长口径", evidence, original=claim.value)
    reason = f"({cell.value} − {prior.value}) ÷ {prior.value} × 100%，结果保留两位小数"
    status = "difference" if claim.value is not None and claim.value != rate else "verified"
    difference = None if claim.value is None else rate - claim.value
    return Finding(status, reason, evidence, claim.value, rate, difference)


_RULES = (
    ("BS1", "资产总计 = 负债合计 + 所有者权益合计", "total_assets",
     (("total_liabilities", 1), ("total_equity", 1))),
    ("BS2", "资产总计 = 负债和所有者权益总计", "total_assets",
     (("total_liabilities_and_equity", 1),)),
    ("IS1", "净利润 = 利润总额 − 所得税费用", "net_income",
     (("income_before_tax", 1), ("income_tax_expense", -1))),
    ("CF1", "期末现金 = 期初现金 + 现金净增加额", "cash_end_of_period",
     (("cash_beginning_of_period", 1), ("net_change_in_cash", 1))),
    ("CF2", "现金净增加额 = 经营 + 投资 + 筹资现金流净额 + 汇率变动影响", "net_change_in_cash",
     (("net_cash_from_operating_activities", 1), ("net_cash_from_investing_activities", 1),
      ("net_cash_from_financing_activities", 1), ("effect_of_exchange_rate_on_cash", 1))),
    ("CROSS1", "资产负债表现金及现金等价物 = 现金流量表期末现金及现金等价物", "cash_and_cash_equivalents",
     (("cash_end_of_period", 1),)),
)


def check_rules(facts: dict[str, dict], cells: dict[str, Cell]) -> list[tuple[str, str, Finding]]:
    grouped = defaultdict(list)
    for fact in primary_facts(facts):
        if fact["statement"] == "cash_flow_statement" and fact.get("canonical_name") == "net_income":
            continue
        grouped[fact.get("canonical_name")].append(fact)
    checks = []
    for code, title, left, terms in _RULES:
        keys = [left, *(key for key, _ in terms)]
        candidates = [grouped[key] for key in keys]
        if any(len(group) != 1 for group in candidates):
            checks.append((code, title, Finding("review", "勾稽所需本期科目缺失或存在重复")))
            continue
        inputs = [group[0] for group in candidates]
        context = {(f["period_end"], f.get("currency"), f.get("unit"), f.get("consolidation_scope")) for f in inputs}
        if len(context) != 1 or any(f.get("dimensions") for f in inputs):
            checks.append((code, title, Finding("review", "勾稽涉及不同期间、币种、维度或合并口径")))
            continue
        observed = [cells.get(f["fact_id"]) for f in inputs]
        if any(cell is None for cell in observed):
            checks.append((code, title, Finding("review", "原件缺少可核验的组成项")))
            continue
        documented = [cell for cell in observed if cell is not None]
        evidence = tuple(cell.evidence for cell in documented)
        if code == "CROSS1" and "restricted cash" in documented[1].label.casefold():
            checks.append((code, title, Finding("review", "现金流量表期末项目含受限现金，需核对与资产负债表的口径", evidence)))
            continue
        if len({(c.year, c.currency, c.unit, c.scope) for c in documented}) != 1:
            checks.append((code, title, Finding("review", "原件单元格的勾稽口径不一致", evidence)))
            continue
        reader = [numeric_value(f) for f in inputs]
        source_difference = documented[0].value - sum(c.value * sign for c, (_, sign) in zip(documented[1:], terms))
        reader_difference = reader[0] - sum(value * sign for value, (_, sign) in zip(reader[1:], terms))
        tolerance = sum(cell.resolution for cell in documented) / 2
        status = "difference" if max(abs(reader_difference), abs(source_difference)) > tolerance else "verified"
        why = f"JSON 数值差额 {reader_difference}，原件差额 {source_difference}，披露精度容差 {tolerance}"
        checks.append((code, title, Finding(status, why, evidence)))
    return checks
