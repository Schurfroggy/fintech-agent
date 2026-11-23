"""Adapter: run the vendored FinReporting US extractor and normalise its output.

FinReporting owns the SEC/XBRL extraction and candidate ranking. We only:
  1. invoke it as a subprocess (keeps upstream byte-identical),
  2. map its canonical field names onto our canonical concepts,
  3. rebuild ``FinancialFact`` objects with evidence, so everything downstream
     (agent loop, validation, chat, JSON contract, Auditor) works unchanged.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from ..models import (
    ConsolidationScope,
    DocumentFormat,
    DocumentMeta,
    Evidence,
    ExtractionIssue,
    ExtractionMethod,
    FinancialFact,
    IssueCategory,
    MappingMethod,
    PeriodType,
    Severity,
    SourceLocation,
    StatementType,
    ValueStatus,
    XbrlFactDetail,
)

VENDOR = Path(__file__).resolve().parents[3] / "vendor" / "finreporting"

#: FinReporting US field -> our canonical concept.
FIELD_MAP: dict[str, str] = {
    # income statement
    "total_revenue": "revenue",
    "cost_of_revenue": "cost_of_revenue",
    "gross_profit": "gross_profit",
    "operating_expenses": "operating_expenses",
    "operating_income": "operating_income",
    "non_operating_income_expense_net": "other_income_expense_net",
    "income_before_income_taxes": "income_before_tax",
    "provision_for_income_taxes": "income_tax_expense",
    "net_income": "net_income",
    "net_income_per_share_basic": "earnings_per_share_basic",
    "net_income_per_share_diluted": "earnings_per_share_diluted",
    "shares_outstanding_basic": "weighted_average_shares_basic",
    "shares_outstanding_diluted": "weighted_average_shares_diluted",
    # balance sheet
    "total_assets": "total_assets",
    "cash_and_cash_equivalents": "cash_and_cash_equivalents",
    "marketable_securities_current": "short_term_investments",
    "marketable_securities_noncurrent": "marketable_securities_noncurrent",
    "inventories": "inventory",
    "accounts_receivable": "accounts_receivable",
    "other_current_assets": "other_current_assets",
    "total_current_assets": "total_current_assets",
    "property_plant_and_equipment_net": "property_plant_and_equipment_net",
    "goodwill": "goodwill",
    "intangible_assets": "intangible_assets",
    "other_noncurrent_assets": "other_noncurrent_assets",
    "accounts_payable": "accounts_payable",
    "short_term_debt": "short_term_debt",
    "other_current_liabilities": "accrued_liabilities",
    "total_current_liabilities": "total_current_liabilities",
    "long_term_debt": "long_term_debt",
    "other_noncurrent_liabilities": "other_noncurrent_liabilities",
    "total_liabilities": "total_liabilities",
    "total_shareholders_equity": "total_equity",
    "accumulated_other_comprehensive_income_or_loss": "accumulated_other_comprehensive_income",
    "common_stock": "common_stock",
    "additional_paid_in_capital": "additional_paid_in_capital",
    "retained_earnings": "retained_earnings",
    "noncontrolling_interests": "noncontrolling_interests",
    "total_liabilities_and_shareholders_equity": "total_liabilities_and_equity",
    # cash flow (net_income reappears; handled per statement)
    "net_cash_operating": "net_cash_from_operating_activities",
    "net_cash_investing": "net_cash_from_investing_activities",
    "net_cash_financing": "net_cash_from_financing_activities",
    "effect_of_exchange_rates_on_cash": "effect_of_exchange_rate_on_cash",
    "net_change_in_cash": "net_change_in_cash",
    "cash_beginning_of_period": "cash_beginning_of_period",
    "cash_end_of_period": "cash_end_of_period",
}

SHEET_STATEMENT = {
    "US_FIN_IS": StatementType.INCOME_STATEMENT,
    "US_FIN_BS": StatementType.BALANCE_SHEET,
    "US_FIN_CF": StatementType.CASH_FLOW_STATEMENT,
}

PER_SHARE = {"net_income_per_share_basic", "net_income_per_share_diluted"}
SHARES = {"shares_outstanding_basic", "shares_outstanding_diluted"}


class FinReportingError(RuntimeError):
    pass


SEC_UA = "finreader-research/0.1 (research@example.com)"


def resolve_cik(symbol: str) -> str:
    """Ticker -> zero-padded CIK using SEC's public mapping file."""
    import urllib.request

    req = urllib.request.Request(
        "https://www.sec.gov/files/company_tickers.json", headers={"User-Agent": SEC_UA}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    wanted = symbol.upper()
    for row in data.values():
        if row.get("ticker", "").upper() == wanted:
            return str(row["cik_str"]).zfill(10)
    raise FinReportingError(f"unknown ticker: {symbol}")


def run_us_extraction(symbol: str, cik: str, workdir: Path, *, timeout: int = 240) -> Path:
    """Invoke the vendored extractor; returns the generated xlsx path."""
    script = VENDOR / "US" / "export_three_statements_excel.py"
    if not script.exists():
        raise FinReportingError(f"vendored script missing: {script}")
    workdir.mkdir(parents=True, exist_ok=True)
    out = (workdir / f"{symbol.upper()}_3statements.xlsx").resolve()
    cmd = [sys.executable, str(script), "--symbol", symbol.upper(), "--cik", cik, "--out", str(out)]
    proc = subprocess.run(
        cmd,
        cwd=str(VENDOR),
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**__import__("os").environ, "PYTHONPATH": str(VENDOR)},
    )
    if proc.returncode != 0 or not out.exists():
        raise FinReportingError(
            "FinReporting US extractor failed\n"
            f"cmd: {' '.join(cmd)}\nstdout:\n{proc.stdout[-2000:]}\nstderr:\n{proc.stderr[-2000:]}"
        )
    return out


def _candidates(xlsx: Path) -> dict[tuple[str, str], dict]:
    """Top-ranked candidate fact per (statement, field) from the provenance sheet."""
    import pandas as pd

    try:
        df = pd.read_excel(xlsx, sheet_name="RAW_US_FIELD_CANDIDATES")
    except Exception:  # noqa: BLE001 - sheet is optional
        return {}
    best: dict[tuple[str, str], dict] = {}
    for row in df.to_dict("records"):
        key = (str(row.get("statement")), str(row.get("field_name")))
        rank = row.get("candidate_rank")
        if key not in best or (rank is not None and rank < best[key].get("candidate_rank", 999)):
            best[key] = row
    return best


def _period(statement: StatementType, fy_end: date) -> tuple[PeriodType, date | None]:
    if statement is StatementType.BALANCE_SHEET:
        return PeriodType.INSTANT, None
    start = date(fy_end.year - 1, fy_end.month, fy_end.day) + timedelta(days=1)
    return PeriodType.DURATION, start


def to_facts(
    xlsx: Path,
    *,
    source_name: str,
) -> tuple[list[FinancialFact], list[ExtractionIssue], DocumentMeta]:
    """Convert a FinReporting workbook into our fact model."""
    import pandas as pd

    issues: list[ExtractionIssue] = []
    facts: list[FinancialFact] = []
    cands = _candidates(xlsx)
    book = pd.ExcelFile(xlsx)

    meta_row: dict = {}
    for sheet in SHEET_STATEMENT:
        if sheet in book.sheet_names:
            meta_row = pd.read_excel(book, sheet_name=sheet).to_dict("records")[0]
            break
    fy_end_raw = meta_row.get("fiscal_year_end_date")
    fy_end = pd.Timestamp(fy_end_raw).date() if fy_end_raw is not None and not pd.isna(fy_end_raw) else None
    if fy_end is None:
        raise FinReportingError("workbook has no fiscal_year_end_date")
    currency = meta_row.get("currency") or "USD"
    company = meta_row.get("symbol")

    for sheet, statement in SHEET_STATEMENT.items():
        if sheet not in book.sheet_names:
            issues.append(
                ExtractionIssue(
                    issue_id=f"I{len(issues) + 1:04d}",
                    stage="extract",
                    severity=Severity.ERROR,
                    category=IssueCategory.STATEMENT_MISSING,
                    code="FINREPORTING_SHEET_MISSING",
                    message=f"{sheet} missing from FinReporting workbook",
                    statement=statement,
                )
            )
            continue
        df = pd.read_excel(book, sheet_name=sheet)
        for row in df.to_dict("records"):
            period_type, period_start = _period(statement, fy_end)
            for field, raw_value in row.items():
                if field not in FIELD_MAP:
                    continue
                if raw_value is None or (isinstance(raw_value, float) and pd.isna(raw_value)):
                    continue
                try:
                    value = Decimal(str(raw_value))
                except Exception:  # noqa: BLE001
                    issues.append(
                        ExtractionIssue(
                            issue_id=f"I{len(issues) + 1:04d}",
                            stage="extract",
                            severity=Severity.WARNING,
                            category=IssueCategory.NUMERIC_CONVERSION,
                            code="FINREPORTING_BAD_NUMBER",
                            message=f"{statement.value}.{field}: {raw_value!r}",
                            statement=statement,
                        )
                    )
                    continue
                unit = "per_share" if field in PER_SHARE else ("shares" if field in SHARES else "currency")
                cand = cands.get(("IS" if statement is StatementType.INCOME_STATEMENT else "BS" if statement is StatementType.BALANCE_SHEET else "CF", field), {})
                tag = str(cand.get("tag") or field)
                ctx = str(cand.get("context_ref") or "")
                loc = SourceLocation(
                    file=source_name,
                    page=None,
                    section_heading=f"{statement.value} (FinReporting {sheet})",
                )
                xbrl = XbrlFactDetail(
                    concept=tag,
                    context_ref=ctx or None,
                    unit_ref=str(cand.get("unit_ref") or "") or None,
                    decimals=int(cand["decimals"]) if cand.get("decimals") is not None and not pd.isna(cand.get("decimals")) else None,
                    value_text=str(value),
                    period_start=period_start,
                    period_end=fy_end,
                    is_inline=False,
                    source_document=source_name,
                )
                ev = Evidence(
                    evidence_id=f"E-{statement.value[:2]}-{field}",
                    location=loc,
                    original_text=f"{tag} = {value} ({ctx or 'no context'})",
                    parser="finreporting.US.export_three_statements_excel",
                    extraction_method=ExtractionMethod.XBRL_FACT,
                    xbrl=xbrl,
                )
                facts.append(
                    FinancialFact(
                        fact_id=f"FR-{statement.value[:2]}-{field}",
                        statement=statement,
                        canonical_name=FIELD_MAP[field],
                        original_name=field,
                        value=value,
                        raw_value=value,
                        raw_value_text=str(value),
                        value_status=ValueStatus.PRESENT,
                        currency=None if unit != "currency" else currency,
                        unit=unit,
                        scale=1,
                        period_type=period_type,
                        period_start=period_start,
                        period_end=fy_end,
                        fiscal_year=fy_end.year,
                        period_label=f"FY{fy_end.year}" if period_start else fy_end.isoformat(),
                        is_comparative=False,
                        consolidation_scope=ConsolidationScope.CONSOLIDATED,
                        source=loc,
                        evidence=[ev],
                        extraction_method=ExtractionMethod.XBRL_FACT,
                        mapping_method=MappingMethod.XBRL_CONCEPT,
                        mapping_confidence=0.95,
                        confidence=0.95,
                        notes="extracted by FinReporting US module",
                    )
                )

    doc = DocumentMeta(
        file=source_name,
        format=DocumentFormat.FINREPORTING,
        file_size_bytes=xlsx.stat().st_size,
        sha256=__import__("hashlib").sha256(xlsx.read_bytes()).hexdigest(),
        company_name=str(company) if company else None,
        company_name_source="finreporting:symbol",
        period_end=fy_end,
        fiscal_year=fy_end.year,
        fiscal_period=f"FY{fy_end.year}",
        currency_hint=currency,
        scale_hint=1,
        form_type=str(meta_row.get("form_type") or "10-K"),
    )
    return facts, issues, doc


__all__ = [
    "FIELD_MAP",
    "FinReportingError",
    "resolve_cik",
    "run_us_extraction",
    "to_facts",
]
