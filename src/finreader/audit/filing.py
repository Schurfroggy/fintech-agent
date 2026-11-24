"""Search a filing and read dated cells directly from its primary statements."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Iterable

from ..filing_source import PdfSource, pdf_fingerprint
from .models import Cell, Evidence

_STATEMENTS = {"资产负债表": "balance_sheet", "利润表": "income_statement", "现金流量表": "cash_flow_statement"}
DISCLOSURE_SCALES = {"亿元": 100_000_000, "百万元": 1_000_000, "万元": 10_000, "千元": 1_000, "元": 1}
_UNIT = re.compile(r"(?:金额)?单位\s*(?:为)?\s*[:：]\s*(人民币|美元|港币|港元|日元)?\s*(亿元|百万元|万元|千元|元)")
_CURRENCY = {"人民币": "CNY", "美元": "USD", "港币": "HKD", "港元": "HKD", "日元": "JPY"}
_YEAR = re.compile(r"(?<!\d)(20\d{2})\s*年\s*(?:(\d{1,2})\s*月\s*(\d{1,2})\s*日|度|末)?")
_COVER = re.compile(r"(?<!\d)(20\d{2})\s*年\s*年\s*度\s*报\s*告")
_HEADING = re.compile(r"^(?:(?:\d+|[一二三四五六七八九十]+)[、.]\s*)?(合并|母公司)?\s*(资产负债表|利润表|现金流量表)$")
_STOP = re.compile(r"^(?:(?:第.{1,3}节|\d+[、.]|[一二三四五六七八九十]+[、.])\s*)?(?:合并|母公司)?(?:所有者权益变动表|股东权益变动表|财务报表附注|公司基本情况)$")
_PREFIX = re.compile(r"^(?:(?:[一二三四五六七八九十]+|\d+)[、.]|\([一二三四五六七八九十\d]+\))\s*")
_AMOUNT = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_NUMBER = re.compile(rf"(?:[+\-−]?{_AMOUNT}|\({_AMOUNT}\))")
_EMPTY = {"—", "–", "-", "--", "－", "不适用"}

# Exact labels in the primary statements. Terms such as 货币资金 and 应计负债 are
# deliberately independent of cash equivalents and 其他流动负债.
_ALIASES = {
    "total_assets": ("资产总计", "资产合计"),
    "total_liabilities": ("负债合计", "负债总计"),
    "total_equity": ("所有者权益合计", "所有者权益总计", "股东权益合计", "所有者权益(或股东权益)合计"),
    "total_liabilities_and_equity": ("负债和所有者权益总计", "负债及所有者权益总计", "负债和股东权益总计"),
    "total_current_assets": ("流动资产合计",),
    "total_current_liabilities": ("流动负债合计",),
    "cash_and_cash_equivalents": ("现金及现金等价物", "现金及现金等价物余额"),
    "short_term_investments": ("短期投资",),
    "accounts_receivable": ("应收账款",),
    "inventory": ("存货",),
    "other_current_assets": ("其他流动资产",),
    "property_plant_and_equipment_net": ("固定资产", "固定资产净额"),
    "goodwill": ("商誉",),
    "intangible_assets": ("无形资产",),
    "other_noncurrent_assets": ("其他非流动资产",),
    "other_noncurrent_liabilities": ("其他非流动负债",),
    "noncontrolling_interests": ("少数股东权益",),
    "accounts_payable": ("应付账款",),
    "short_term_debt": ("短期借款",),
    "long_term_debt": ("长期借款",),
    "accrued_liabilities": ("应计负债",),
    "common_stock": ("股本", "实收资本"),
    "additional_paid_in_capital": ("资本公积",),
    "retained_earnings": ("未分配利润",),
    "accumulated_other_comprehensive_income": ("其他综合收益",),
    "revenue": ("营业总收入", "营业收入合计"),
    "operating_revenue": ("营业收入",),
    "cost_of_revenue": ("营业成本",),
    "gross_profit": ("毛利", "营业毛利"),
    "operating_expenses": ("经营费用", "营业费用"),
    "operating_income": ("营业利润",),
    "income_before_tax": ("利润总额",),
    "income_tax_expense": ("所得税费用",),
    "research_and_development_expense": ("研发费用",),
    "net_income": ("净利润",),
    "net_income_attributable_to_parent": (
        "归属于母公司所有者的净利润", "归属于母公司股东的净利润", "归属于上市公司股东的净利润",
    ),
    "earnings_per_share_basic": ("基本每股收益",),
    "earnings_per_share_diluted": ("稀释每股收益",),
    "cash_flow_net_income": ("净利润",),
    "net_cash_from_operating_activities": ("经营活动产生的现金流量净额",),
    "net_cash_from_investing_activities": ("投资活动产生的现金流量净额",),
    "net_cash_from_financing_activities": ("筹资活动产生的现金流量净额",),
    "effect_of_exchange_rate_on_cash": ("汇率变动对现金及现金等价物的影响",),
    "net_change_in_cash": ("现金及现金等价物净增加额", "现金及现金等价物净变动额"),
    "cash_beginning_of_period": ("期初现金及现金等价物余额",),
    "cash_end_of_period": ("期末现金及现金等价物余额",),
}
_EPS = {"基本每股收益", "稀释每股收益"}


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def label_key(text: str) -> str:
    label = _PREFIX.sub("", normalize(text).strip())
    label = re.sub(r"^(?:其中|加|减)\s*:\s*", "", label)
    label = re.sub(r"\((?:或股东权益|或股东)\)", "", label)
    label = re.sub(r"\((?:亏损|净亏损|损失|元/股).*$", "", label)
    return re.sub(r"\s+", "", label).rstrip(":")


def decimal_token(text: str) -> Decimal | None:
    token = normalize(text).strip()
    if not _NUMBER.fullmatch(token):
        return None
    if token.startswith("("):
        token = "-" + token[1:-1]
    return Decimal(token.replace(",", "").replace("−", "-"))


@dataclass
class _Table:
    statement: str
    section: str
    scope: str
    scale: int | None = None
    currency: str | None = None
    periods: tuple[tuple[int, str | None, str], ...] = ()
    as_of: tuple[int, str | None, str] | None = None
    header_page: int | None = None
    unit_label: str = ""
    unit_page: int | None = None


def _column(match: re.Match) -> tuple[int, str | None, str]:
    year = int(match[1])
    end = date(year, int(match[2]), int(match[3])).isoformat() if match[2] and match[3] else None
    return year, end, match[0]


def _cells(pages: tuple[tuple[str, ...], ...], currency: str | None) -> Iterable[Cell]:
    table = None
    for page, lines in enumerate(pages, start=1):
        for i, line in enumerate(lines):
            normalized = normalize(line).strip()
            heading = _HEADING.fullmatch(normalized)
            if heading:
                scope = {"合并": "consolidated", "母公司": "parent_only"}.get(heading[1], "unknown")
                table = _Table(_STATEMENTS[heading[2]], normalized, scope, currency=currency)
                continue
            if table is None:
                continue
            if _STOP.fullmatch(normalized):
                table = None
                continue
            unit_match = _UNIT.search(normalized)
            if unit_match:
                table.scale = DISCLOSURE_SCALES[unit_match[2]]
                table.currency = _CURRENCY.get(unit_match[1], currency)
                table.unit_label = "".join(unit_match.groups(default=""))
                table.unit_page = page
                continue
            years = tuple(_YEAR.finditer(normalized))
            if table.statement == "balance_sheet" and len(years) == 1 and years[0][0] == normalized:
                try:
                    table.as_of = _column(years[0])
                except ValueError:
                    table.as_of = None
                continue
            balances = re.findall(r"期末余额|期初余额|上年年末余额", normalized)
            if normalized.startswith("项目") and table.as_of and len(balances) == 2:
                year, end, _ = table.as_of
                prior_end = f"{year - 1}-12-31" if end and end.endswith("-12-31") else None
                table.periods = tuple(
                    (year, end, label) if label == "期末余额" else (year - 1, prior_end, label)
                    for label in balances
                )
                table.header_page = page
                continue
            if (normalized.startswith("项目") or re.match(r"^20\d{2}\s*年", normalized)) and years:
                try:
                    table.periods = tuple(_column(year) for year in years)
                except ValueError:
                    table.periods = ()
                table.header_page = page
                continue
            if table.scale is None or not table.periods:
                continue
            tokens = normalized.split()
            count = 0
            for token in reversed(tokens):
                if token not in _EMPTY and decimal_token(token) is None:
                    break
                count += 1
            if count != len(table.periods):
                continue
            printed_tokens = line.split()[-count:]
            label = " ".join(tokens[:-count])
            text = line
            start_line = i + 1
            if not label and i:
                label = lines[i - 1]
                text = f"{label} {line}"
                start_line -= 1
            if label.endswith("现金及现金等价物的") and i + 1 < len(lines) and lines[i + 1].strip() == "影响":
                label += "影响"
                text += " 影响"
            label = label_key(label)
            if not label or not re.search(r"[\u3400-\u9fff]", label):
                continue
            unit = "per_share" if label in _EPS else "currency"
            scale = 1 if unit == "per_share" else table.scale
            for column, (period, token) in enumerate(zip(table.periods, tokens[-count:]), start=1):
                amount = decimal_token(token)
                if amount is not None:
                    year, end, column_text = period
                    evidence = Evidence(
                        id=f"p{page}-l{start_line}-c{column}",
                        page=page,
                        line=start_line,
                        text=text,
                        section=table.section,
                        column=column_text,
                        header_page=table.header_page,
                        unit_label=table.unit_label if unit == "currency" else "",
                        unit_page=table.unit_page if unit == "currency" else None,
                    )
                    yield Cell(
                        evidence, table.statement, table.scope, label, year, end, amount, scale,
                        table.currency, unit,
                        raw_text=printed_tokens[column - 1] if len(printed_tokens) == count else token,
                    )


class Filing:
    normalized_reader_scale = None

    def __init__(self, source: PdfSource):
        import pdfplumber

        if pdf_fingerprint(source.path) != source.sha256:
            raise ValueError("原件指纹与读表记录不同")
        with pdfplumber.open(source.path) as pdf:
            pages = []
            for page in pdf.pages:
                pages.append(tuple((page.extract_text() or "").splitlines()))
                page.close()
        if pdf_fingerprint(source.path) != source.sha256:
            raise ValueError("原件在建立索引期间发生变化")
        self.pages = tuple(pages)
        if not any(self.pages):
            raise ValueError("原年报没有可提取的文本")
        cover = "\n".join(line for page in self.pages[:3] for line in page)
        year = _COVER.search(cover)
        self.year = int(year[1]) if year else None
        self.currency = self._report_currency()
        self.cells = tuple(_cells(self.pages, self.currency))
        self.evidence = {cell.evidence.id: cell.evidence for cell in self.cells}
        self.fiscal_ends = {}
        for year in {cell.year for cell in self.cells}:
            dates = {
                cell.period_end for cell in self.cells
                if cell.year == year and cell.statement == "balance_sheet"
                and cell.scope == "consolidated" and cell.period_end
            }
            if len(dates) == 1:
                self.fiscal_ends[year] = dates.pop()

    def _report_currency(self) -> str | None:
        detected = set()
        for lines in self.pages:
            for line in lines:
                if "记账本位币" not in line and "列报货币" not in line and "财务报表以" not in line:
                    continue
                for label, currency in _CURRENCY.items():
                    pattern = rf"(?:以{label}为记账本位币|记账本位币(?:为|是|[:：])\s*{label}|财务报表以{label}|列报货币(?:为|是|[:：])\s*{label})"
                    if re.search(pattern, re.sub(r"\s", "", line)):
                        detected.add(currency)
        return next(iter(detected)) if len(detected) == 1 else None

    def lines(self, page: int, start: int, count: int) -> list[Evidence]:
        if not 1 <= page <= len(self.pages) or start < 1:
            raise ValueError("PDF 页码或行号超出范围")
        return [self._line(page, i) for i in range(start, min(start + count, len(self.pages[page - 1]) + 1))]

    def _line(self, page: int, line: int) -> Evidence:
        ref = Evidence(f"p{page}-l{line}", page, line, self.pages[page - 1][line - 1])
        self.evidence[ref.id] = ref
        return ref

    def search(self, query: str, limit: int = 8) -> list[Evidence]:
        terms = tuple(normalize(term).casefold() for term in query.split() if term)
        if not terms:
            raise ValueError("搜索词不能为空")
        matches = []
        for page, lines in enumerate(self.pages, start=1):
            for i, line in enumerate(lines, start=1):
                text = normalize(line).casefold()
                if all(term in text for term in terms):
                    matches.append(self._line(page, i))
                    if len(matches) == limit:
                        return matches
        return matches

    def matching_cells(self, fact: dict, year: int) -> list[Cell]:
        aliases = _ALIASES.get(fact.get("canonical_name"), ())
        original = fact.get("original_name", "")
        labels = {label_key(item) for item in aliases or (original,) if item}
        return [
            cell for cell in self.cells
            if cell.statement == fact["statement"]
            and cell.scope == fact.get("consolidation_scope")
            and cell.year == year
            and cell.label in labels
        ]
