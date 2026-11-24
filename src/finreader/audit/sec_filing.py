"""Read visible 10-K statements and narrative from the SEC's Inline XBRL HTML."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import chain, islice
from textwrap import wrap

from ..filing_source import SecHtmlSource
from ..models import XbrlFactDetail
from .filing import decimal_token, normalize
from .models import Cell, Evidence

_HTML = "{http://www.w3.org/1999/xhtml}"
_IX = "{http://www.xbrl.org/2013/inlineXBRL}"
_XBRL = "{http://www.xbrl.org/2003/instance}"
_HEADINGS = {
    "consolidated balance sheets": "balance_sheet",
    "consolidated statements of income": "income_statement",
    "consolidated statements of operations": "income_statement",
    "consolidated statements of cash flows": "cash_flow_statement",
}
# FinReporting only preserves a specific XBRL concept for some workbook rows.
# These aliases locate directly reported rows without using the extracted amount.
_ALIASES = {
    "accounts_payable": ("AccountsPayableCurrent",),
    "accounts_receivable": ("AccountsReceivableNetCurrent",),
    "accumulated_other_comprehensive_income_or_loss": (
        "AccumulatedOtherComprehensiveIncomeLossNetOfTax",
    ),
    "additional_paid_in_capital": ("AdditionalPaidInCapital", "AdditionalPaidInCapitalCommonStock"),
    "cash_and_cash_equivalents": ("CashAndCashEquivalentsAtCarryingValue",),
    "common_stock": ("CommonStockValue",),
    "cost_of_revenue": ("CostOfRevenue", "CostOfGoodsAndServicesSold"),
    "effect_of_exchange_rates_on_cash": (
        "EffectOfExchangeRateOnCashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ),
    "goodwill": ("Goodwill",),
    "gross_profit": ("GrossProfit",),
    "income_before_income_taxes": (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
    ),
    "intangible_assets": (
        "IntangibleAssetsNetExcludingGoodwill",
        "IntangibleAssetExcludingGoodwillAfterAccumulatedAmortizationNoncurrent",
    ),
    "inventories": ("InventoryNet",),
    "long_term_debt": ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligationsNoncurrent"),
    "marketable_securities_current": ("MarketableSecuritiesCurrent",),
    "marketable_securities_noncurrent": ("MarketableSecuritiesNoncurrent",),
    "net_cash_financing": ("NetCashProvidedByUsedInFinancingActivities",),
    "net_cash_investing": ("NetCashProvidedByUsedInInvestingActivities",),
    "net_cash_operating": ("NetCashProvidedByUsedInOperatingActivities",),
    "net_change_in_cash": (
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsPeriodIncreaseDecreaseIncludingExchangeRateEffect",
    ),
    "net_income": ("NetIncomeLoss", "ProfitLoss"),
    "net_income_per_share_basic": ("EarningsPerShareBasic",),
    "net_income_per_share_diluted": ("EarningsPerShareDiluted",),
    "non_operating_income_expense_net": ("NonoperatingIncomeExpense",),
    "operating_expenses": ("OperatingExpenses",),
    "operating_income": ("OperatingIncomeLoss",),
    "other_current_assets": ("OtherAssetsCurrent", "PrepaidExpenseAndOtherAssetsCurrent"),
    "other_current_liabilities": ("OtherLiabilitiesCurrent",),
    "other_noncurrent_assets": ("OtherAssetsNoncurrent",),
    "other_noncurrent_liabilities": ("OtherLiabilitiesNoncurrent",),
    "property_plant_and_equipment_net": (
        "PropertyPlantAndEquipmentNet",
        "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization",
    ),
    "provision_for_income_taxes": ("IncomeTaxExpenseBenefit",),
    "retained_earnings": ("RetainedEarningsAccumulatedDeficit",),
    "shares_outstanding_basic": ("WeightedAverageNumberOfSharesOutstandingBasic",),
    "shares_outstanding_diluted": ("WeightedAverageNumberOfDilutedSharesOutstanding",),
    "short_term_debt": (
        "ShortTermBorrowings", "LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent",
    ),
    "total_assets": ("Assets",),
    "total_current_assets": ("AssetsCurrent",),
    "total_current_liabilities": ("LiabilitiesCurrent",),
    "total_liabilities": ("Liabilities",),
    "total_liabilities_and_shareholders_equity": ("LiabilitiesAndStockholdersEquity",),
    "total_revenue": ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"),
    "total_shareholders_equity": ("StockholdersEquity",),
    "cash_beginning_of_period": ("cash_beginning_of_period",),
    "cash_end_of_period": ("cash_end_of_period",),
}
_CASH_BALANCE = (
    "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    "CashAndCashEquivalentsAtCarryingValue",
)


@dataclass(frozen=True)
class _Period:
    end: date
    start: date | None


@dataclass(frozen=True)
class _ReportedCell:
    evidence: Evidence
    statement: str
    label: str
    concept: str
    period: _Period
    printed: Decimal
    scale: int
    currency: str | None
    unit: str
    xbrl: XbrlFactDetail


def _text(node) -> str:
    return " ".join("".join(node.itertext()).split())


def _row_cells(row) -> list:
    return [box for box in row if box.tag in {_HTML + "td", _HTML + "th"}]


def _table_heading(table) -> str:
    siblings = chain(table.itersiblings(preceding=True), table.getparent().itersiblings(preceding=True))
    for sibling in islice(siblings, 6):
        if not isinstance(sibling.tag, str):
            continue
        title = _text(sibling)
        if title and not title.casefold().startswith("(in "):
            return title
    return ""


def _check_cover(root, source: SecHtmlSource) -> None:
    cover = {node.get("name"): _text(node) for node in root.iter(_IX + "nonNumeric")}
    reported_date = cover.get("dei:DocumentPeriodEndDate", "")
    try:
        period_end = datetime.strptime(reported_date, "%B %d, %Y").date().isoformat()
    except ValueError as exc:
        raise ValueError("无法从 SEC 10-K 封面确认报告期末") from exc
    if (
        cover.get("dei:DocumentType") != "10-K"
        or cover.get("dei:EntityCentralIndexKey", "").zfill(10) != source.cik.zfill(10)
        or period_end != source.period_end
    ):
        raise ValueError("SEC 10-K 文件类型、CIK 或期末与配对记录不同")


def _periods(root, cik: str) -> dict[str, _Period]:
    periods = {}
    for node in root.iter(_XBRL + "context"):
        entity = node.find(f"{_XBRL}entity")
        if entity is None or entity.findtext(_XBRL + "identifier", "").zfill(10) != cik.zfill(10):
            continue
        if entity.find(_XBRL + "segment") is not None or node.find(_XBRL + "scenario") is not None:
            continue
        period = node.find(_XBRL + "period")
        if period is None:
            continue
        end = period.findtext(_XBRL + "instant") or period.findtext(_XBRL + "endDate")
        start = period.findtext(_XBRL + "startDate")
        if node.get("id") and end:
            periods[node.get("id")] = _Period(
                date.fromisoformat(end), date.fromisoformat(start) if start else None,
            )
    return periods


def _units(root) -> dict[str, tuple[str, str | None]]:
    units = {}
    for node in root.iter(_XBRL + "unit"):
        direct = node.findtext(_XBRL + "measure", "")
        numerator = node.findtext(f"{_XBRL}divide/{_XBRL}unitNumerator/{_XBRL}measure", "")
        denominator = node.findtext(f"{_XBRL}divide/{_XBRL}unitDenominator/{_XBRL}measure", "")
        if direct.startswith("iso4217:"):
            units[node.get("id")] = ("currency", direct.split(":", 1)[1])
        elif direct == "xbrli:shares":
            units[node.get("id")] = ("shares", None)
        elif numerator.startswith("iso4217:") and denominator == "xbrli:shares":
            units[node.get("id")] = ("per_share", numerator.split(":", 1)[1])
    return units


def _amount(node) -> tuple[Decimal, int] | None:
    transform = node.get("format", "").rsplit(":", 1)[-1]
    sign = node.get("sign")
    try:
        exponent = int(node.get("scale", "0"))
    except ValueError:
        return None
    if transform not in {"", "num-dot-decimal", "fixed-zero"} or sign not in {None, "-"} or exponent < 0:
        return None
    printed = Decimal(0) if transform == "fixed-zero" else decimal_token(_text(node))
    if printed is None:
        return None
    return (-abs(printed) if sign == "-" else printed), 10 ** exponent


def _index(body) -> tuple[list[list[Evidence]], dict]:
    sections: list[list[Evidence]] = [[]]
    row_locations = {}
    anchor = None
    for block in body:
        style = block.get("style", "").replace(" ", "").lower()
        if not isinstance(block.tag, str) or "display:none" in style:
            continue
        if block.tag in {_HTML + "script", _HTML + "style", _IX + "header"}:
            continue
        if block.tag == _HTML + "hr" and "page-break-after:" in style:
            sections.append([])
            continue
        anchor = block.get("id") or anchor
        table = block if block.tag == _HTML + "table" else block.find(_HTML + "table")
        if table is None:
            parts = [(None, _text(block))]
        else:
            parts = []
            if block is not table:
                parts.extend((None, _text(node)) for node in block if node is not table and isinstance(node.tag, str))
            parts.extend(
                (row, " ".join(_text(box) for box in _row_cells(row)))
                for row in table.iter(_HTML + "tr")
            )
        page = len(sections)
        lines = sections[-1]
        for row, text in parts:
            if row is not None:
                row_locations[row] = (page, len(lines) + 1)
            for excerpt in wrap(text, width=590, break_long_words=False, break_on_hyphens=False):
                line = len(lines) + 1
                lines.append(Evidence(f"h{page}-l{line}", page, line, excerpt, anchor=anchor))
    return sections, row_locations


def _reported_cells(root, source: SecHtmlSource, row_locations: dict):
    periods, units = _periods(root, source.cik), _units(root)
    for table in root.iter(_HTML + "table"):
        title = _table_heading(table)
        statement = _HEADINGS.get(title.casefold())
        if not statement:
            continue
        for row in table.iter(_HTML + "tr"):
            boxes = _row_cells(row)
            if len(boxes) < 2 or row not in row_locations:
                continue
            label = _text(boxes[0])
            text = " ".join(text for box in boxes if (text := _text(box)))
            page, line = row_locations[row]
            for box in boxes[1:]:
                for node in box.iter(_IX + "nonFraction"):
                    prefix, _, concept = node.get("name", "").partition(":")
                    period = periods.get(node.get("contextRef"))
                    unit = units.get(node.get("unitRef"))
                    anchor = node.get("id")
                    if prefix != "us-gaap" or not period or not unit or not anchor:
                        continue
                    amount = _amount(node)
                    if amount is None:
                        continue
                    decimals = node.get("decimals", "")
                    xbrl = XbrlFactDetail(
                        concept=node.get("name"), namespace_uri=node.nsmap.get(prefix),
                        context_ref=node.get("contextRef"), unit_ref=node.get("unitRef"),
                        decimals=int(decimals) if decimals.lstrip("-").isdigit() else None,
                        value_text=_text(node), entity_identifier=source.cik,
                        period_start=period.start, period_end=period.end, is_inline=True,
                        source_document=f"{source.path.name}#{anchor}",
                    )
                    ref = Evidence(f"ix-{anchor}", page, line, text, section=title, anchor=anchor)
                    yield _ReportedCell(ref, statement, label, concept, period, *amount, unit[1], unit[0], xbrl)


def _cash_position(label: str) -> str | None:
    label = label.casefold()
    if "beginning" in label:
        return "cash_beginning_of_period"
    if "end of period" in label or "ending" in label:
        return "cash_end_of_period"
    return None


class SecHtmlFiling:
    """Index the paired HTML separately from the XBRL instance read by FinReporting."""

    normalized_reader_scale = 1

    def __init__(self, source: SecHtmlSource):
        from lxml import etree

        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        root = etree.fromstring(source.read_verified(), parser)
        _check_cover(root, source)
        body = root.find(_HTML + "body")
        if body is None:
            raise ValueError("SEC 10-K HTML 没有可检索的正文")
        self.sections, row_locations = _index(body)
        self.year = date.fromisoformat(source.period_end).year
        self.evidence = {ref.id: ref for section in self.sections for ref in section}
        reported = list(_reported_cells(root, source, row_locations))
        if not reported:
            raise ValueError("SEC 10-K HTML 没有可识别的合并主表单元格")
        annual = {
            item.period for item in reported
            if item.statement == "income_statement" and item.period.start is not None
        }
        by_end = {period.end: period for period in annual}
        by_prior_end = {
            period.start - timedelta(days=1): period for period in annual if period.start is not None
        }
        self.fiscal_ends = {}
        for year in {period.end.year for period in annual}:
            ends = {period.end.isoformat() for period in annual if period.end.year == year}
            if len(ends) == 1:
                self.fiscal_ends[year] = ends.pop()
        by_concept: dict[tuple[str, str, int], list[Cell]] = defaultdict(list)
        self.cells = []
        for item in reported:
            period = item.period
            concept = item.concept
            if item.statement == "cash_flow_statement" and concept in _CASH_BALANCE:
                concept = _cash_position(item.label)
                if concept is None:
                    continue
                starts = concept == "cash_beginning_of_period"
                period = (by_prior_end if starts else by_end).get(period.end)
                if period is None:
                    continue
            column = period.end.isoformat()
            measurement = f"{item.currency}/股" if item.unit == "per_share" else item.currency or item.unit
            ref = Evidence(
                item.evidence.id, item.evidence.page, item.evidence.line, item.evidence.text,
                section=item.evidence.section, column=column, anchor=item.evidence.anchor,
                unit_label=f"{measurement} × {item.scale:,}",
            )
            cell = Cell(
                ref, item.statement, "consolidated", item.label, period.end.year,
                column, item.printed, item.scale, item.currency, item.unit,
                period_start=period.start.isoformat() if period.start else None,
                xbrl=item.xbrl,
            )
            self.cells.append(cell)
            self.evidence[ref.id] = ref
            by_concept[(cell.statement, concept, cell.year)].append(cell)
        self._by_concept = by_concept

    def lines(self, page: int, start: int, count: int) -> list[Evidence]:
        if not 1 <= page <= len(self.sections) or start < 1:
            raise ValueError("HTML 分段号或行号超出范围")
        return self.sections[page - 1][start - 1:start - 1 + count]

    def search(self, query: str, limit: int = 8) -> list[Evidence]:
        terms = normalize(query).casefold().split()
        if not terms:
            raise ValueError("搜索词不能为空")
        matches = []
        for section in self.sections:
            for ref in section:
                if all(term in normalize(ref.text).casefold() for term in terms):
                    matches.append(ref)
                    if len(matches) == limit:
                        return matches
        return matches

    def matching_cells(self, fact: dict, year: int) -> list[Cell]:
        if fact.get("consolidation_scope") != "consolidated":
            return []
        concepts = _ALIASES.get(fact.get("original_name")) or {
            item["concept"].rsplit(":", 1)[-1] for evidence in fact.get("evidence", ())
            if (item := evidence.get("xbrl")) and item.get("context_ref") and item.get("concept")
        }
        return [
            cell for concept in concepts
            for cell in self._by_concept.get((fact["statement"], concept, year), ())
        ]

    def can_correct(self, original_name: str) -> bool:
        return original_name in _ALIASES
