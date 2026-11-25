"""Adapter: vendored FinReporting extractors (US / CN / JP) -> our fact model.

FinReporting owns extraction. We only:
  1. invoke the market script as a subprocess (upstream stays byte-identical),
  2. map its canonical field names onto our concepts,
  3. rebuild ``FinancialFact`` objects with evidence, so everything downstream
     (validation, export, agent, chat) works unchanged.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from shutil import copyfile

from ..filing_source import PdfSource, pdf_fingerprint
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
SEC_UA = "finreader-research/0.1 (research@example.com)"

#: FinReporting canonical field -> our canonical concept (shared by US/CN/JP).
FIELD_MAP: dict[str, str] = {
    "total_revenue": "revenue",
    "cost_of_revenue": "cost_of_revenue",
    "gross_profit": "gross_profit",
    "operating_expenses": "operating_expenses",
    "operating_income": "operating_income",
    "non_operating_income_expense_net": "other_income_expense_net",
    "income_before_income_taxes": "income_before_tax",
    "provision_for_income_taxes": "income_tax_expense",
    "net_income": "net_income",
    "net_income_attributable_to_parent": "net_income_attributable_to_parent",
    "operating_revenue": "operating_revenue",
    "net_income_per_share_basic": "earnings_per_share_basic",
    "net_income_per_share_diluted": "earnings_per_share_diluted",
    "shares_outstanding_basic": "weighted_average_shares_basic",
    "shares_outstanding_diluted": "weighted_average_shares_diluted",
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
    "net_cash_operating": "net_cash_from_operating_activities",
    "net_cash_investing": "net_cash_from_investing_activities",
    "net_cash_financing": "net_cash_from_financing_activities",
    "effect_of_exchange_rates_on_cash": "effect_of_exchange_rate_on_cash",
    "net_change_in_cash": "net_change_in_cash",
    "cash_beginning_of_period": "cash_beginning_of_period",
    "cash_end_of_period": "cash_end_of_period",
    # CN-only line items that have an unambiguous counterpart
    "rnd_expense": "research_and_development_expense",
}

PER_SHARE = {"net_income_per_share_basic", "net_income_per_share_diluted"}
SHARES = {"shares_outstanding_basic", "shares_outstanding_diluted"}


@dataclass(frozen=True)
class MarketSpec:
    name: str
    script: str
    sheets: dict[StatementType, str]
    currency: str | None


MARKETS: dict[str, MarketSpec] = {
    "us": MarketSpec(
        "us",
        "US/export_three_statements_excel.py",
        {
            StatementType.INCOME_STATEMENT: "US_FIN_IS",
            StatementType.BALANCE_SHEET: "US_FIN_BS",
            StatementType.CASH_FLOW_STATEMENT: "US_FIN_CF",
        },
        None,
    ),
    "cn": MarketSpec(
        "cn",
        "CN/export_three_statements_excel_cn.py",
        {
            StatementType.INCOME_STATEMENT: "CN_FIN_IS",
            StatementType.BALANCE_SHEET: "CN_FIN_BS",
            StatementType.CASH_FLOW_STATEMENT: "CN_FIN_CF",
        },
        "CNY",
    ),
    "jp": MarketSpec(
        "jp",
        "JP/export_three_statements_excel_jp.py",
        {
            StatementType.INCOME_STATEMENT: "JP_FIN_IS",
            StatementType.BALANCE_SHEET: "JP_FIN_BS",
            StatementType.CASH_FLOW_STATEMENT: "JP_FIN_CF",
        },
        "JPY",
    ),
}


class FinReportingError(RuntimeError):
    pass


def resolve_cik(symbol: str) -> str:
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


def run_extraction(
    market: str,
    *,
    symbol: str,
    workdir: Path,
    cik: str | None = None,
    pdf: str | None = None,
    xbrl_zip: str | None = None,
    timeout: int = 600,
    on_pdf_source: Callable[[PdfSource], None] | None = None,
) -> Path:
    """Invoke the vendored market script; returns the generated workbook."""
    spec = MARKETS.get(market)
    if spec is None:
        raise FinReportingError(f"unknown market: {market}")
    script = VENDOR / spec.script
    if not script.exists():
        raise FinReportingError(f"vendored script missing: {script}")

    workdir.mkdir(parents=True, exist_ok=True)
    out = (workdir / f"{market}_{symbol}_3statements.xlsx").resolve()
    cmd = [sys.executable, str(script)]
    original: Path | None = None
    original_digest = None

    if market == "us":
        cmd += ["--symbol", symbol.upper(), "--cik", cik or resolve_cik(symbol), "--out", str(out)]
    elif market == "cn":
        raw_out = (workdir / f"cn_{symbol}_raw.xlsx").resolve()
        if raw_out.exists():
            raw_out.unlink()  # never reuse an intermediate from a previous report
        cmd += [
            "--symbol", symbol,
            "--out", str(out),
            "--raw-out", str(raw_out),
            "--schema-file", str(VENDOR / "schemas" / "CN_Schemas.xlsx"),
        ]
        if pdf:
            original = Path(pdf).resolve()
            if on_pdf_source is not None and original.is_file():
                snapshot = workdir.resolve() / "original" / original.name
                snapshot.parent.mkdir(parents=True, exist_ok=True)
                if snapshot != original:
                    copyfile(original, snapshot)
                original = snapshot
                original_digest = pdf_fingerprint(original)
            cmd += ["--pdf", str(original)]
        elif on_pdf_source is not None:
            original = workdir.resolve() / "original" / f"{symbol}.pdf"
            cmd += ["--download-pdf-to", str(original)]
    else:
        cmd += ["--symbol", symbol, "--out", str(out)]
        if xbrl_zip:
            cmd += ["--xbrl-zip", str(Path(xbrl_zip).resolve())]

    proc = subprocess.run(
        cmd,
        cwd=str(VENDOR),
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**os.environ, "PYTHONPATH": str(VENDOR)},
    )
    if proc.returncode != 0 or not out.exists():
        raise FinReportingError(
            f"FinReporting {market} extractor failed\n"
            f"cmd: {' '.join(cmd)}\nstdout:\n{proc.stdout[-2000:]}\nstderr:\n{proc.stderr[-3000:]}"
        )
    if original is not None and on_pdf_source is not None and original.is_file():
        metadata = {}
        for line in reversed(proc.stdout.splitlines()):
            prefix = "[OK] Filing metadata: "
            if line.startswith(prefix):
                try:
                    candidate = json.loads(line.removeprefix(prefix))
                    if isinstance(candidate, dict) and (VENDOR / candidate.get("pdf_path", "")).resolve() == original:
                        metadata = candidate
                except (TypeError, ValueError):
                    pass
                break
        try:
            digest = original_digest or pdf_fingerprint(original)
        except OSError:
            digest = None
        if digest is not None:
            on_pdf_source(PdfSource(
                path=original,
                sha256=digest,
                announcement_id=metadata.get("source_filing_id") if not pdf else None,
                filing_date=metadata.get("filing_date") if not pdf else None,
                url=metadata.get("pdf_url") or None,
            ))
    return out


def _candidates(xlsx: Path) -> dict[tuple[str, str], dict]:
    import pandas as pd

    try:
        df = pd.read_excel(xlsx, sheet_name="RAW_US_FIELD_CANDIDATES")
    except Exception:  # noqa: BLE001 - only the US workbook carries it
        return {}
    best: dict[tuple[str, str], dict] = {}
    for row in df.to_dict("records"):
        key = (str(row.get("statement")), str(row.get("field_name")))
        rank = row.get("candidate_rank")
        if key not in best or (rank is not None and rank < best[key].get("candidate_rank", 999)):
            best[key] = row
    return best


def _page_lookup(xlsx: Path, sheet: str) -> list[tuple[float, int]]:
    """(printed value, page) pairs from a CN raw sheet; empty when the sheet has no page column."""
    import pandas as pd

    raw_sheet = f"RAW_{sheet}_GEN"
    try:
        df = pd.read_excel(xlsx, sheet_name=raw_sheet)
    except Exception:  # noqa: BLE001 - US workbooks have no such sheet
        return []
    if "page" not in df.columns or "value" not in df.columns:
        return []
    pairs: list[tuple[float, int]] = []
    for row in df.to_dict("records"):
        value, page = row.get("value"), row.get("page")
        if value is None or page is None or pd.isna(value) or pd.isna(page):
            continue
        try:
            pairs.append((float(value), int(page)))
        except (TypeError, ValueError):
            continue
    return pairs


def _find_page(pairs: list[tuple[float, int]], printed) -> int | None:  # noqa: ANN001
    if printed is None or not pairs:
        return None
    target = float(printed)
    best: tuple[float, int] | None = None
    for value, page in pairs:
        diff = abs(value - target)
        if diff <= max(1.0, abs(target) * 0.001) and (best is None or diff < best[0]):
            best = (diff, page)
    return best[1] if best else None


def _period(statement: StatementType, fy_end: date) -> tuple[PeriodType, date | None]:
    if statement is StatementType.BALANCE_SHEET:
        return PeriodType.INSTANT, None
    return PeriodType.DURATION, date(fy_end.year - 1, fy_end.month, fy_end.day) + timedelta(days=1)


_CN_UNITS = (("亿", 100_000_000), ("百万", 1_000_000), ("万", 10_000), ("千", 1_000))


def _reported_scale(row: dict, market: str) -> int:
    """CN workbooks often keep the printed unit (千元/万元/百万元/亿元)."""
    if market != "cn":
        return 1
    text = str(row.get("reported_unit") or "")
    for token, multiplier in _CN_UNITS:
        if token in text:
            return multiplier
    try:
        return int(float(row.get("unit_scale") or 1))
    except Exception:  # noqa: BLE001
        return 1


def _statement_tag(statement: StatementType) -> str:
    return {
        StatementType.INCOME_STATEMENT: "IS",
        StatementType.BALANCE_SHEET: "BS",
        StatementType.CASH_FLOW_STATEMENT: "CF",
    }[statement]


def to_facts(
    xlsx: Path,
    *,
    market: str = "us",
    source_name: str,
    symbol: str | None = None,
) -> tuple[list[FinancialFact], list[ExtractionIssue], DocumentMeta]:
    import pandas as pd

    spec = MARKETS[market]
    issues: list[ExtractionIssue] = []
    facts: list[FinancialFact] = []
    cands = _candidates(xlsx) if market == "us" else {}
    book = pd.ExcelFile(xlsx)

    meta_row: dict = {}
    for sheet in spec.sheets.values():
        if sheet in book.sheet_names:
            meta_row = pd.read_excel(book, sheet_name=sheet).to_dict("records")[0]
            break
    fy_end_raw = meta_row.get("fiscal_year_end_date")
    fy_end = pd.Timestamp(fy_end_raw).date() if fy_end_raw is not None and not pd.isna(fy_end_raw) else None
    if fy_end is None:
        raise FinReportingError("workbook has no fiscal_year_end_date")
    currency = meta_row.get("currency") or spec.currency or "USD"

    def add_issue(severity: Severity, category: IssueCategory, code: str, message: str, statement: StatementType) -> None:
        issues.append(
            ExtractionIssue(
                issue_id=f"I{len(issues) + 1:04d}",
                stage="extract",
                severity=severity,
                category=category,
                code=code,
                message=message,
                statement=statement,
            )
        )

    for statement, sheet in spec.sheets.items():
        if sheet not in book.sheet_names:
            add_issue(
                Severity.ERROR,
                IssueCategory.STATEMENT_MISSING,
                "FINREPORTING_SHEET_MISSING",
                f"{sheet} missing from FinReporting workbook",
                statement,
            )
            continue
        df = pd.read_excel(book, sheet_name=sheet)
        pages = _page_lookup(xlsx, sheet)
        for row in df.to_dict("records"):
            period_type, period_start = _period(statement, fy_end)
            unit_scale = _reported_scale(row, market)
            # upstream diagnostics are surfaced, not judged
            if row.get("anomaly_flag"):
                add_issue(
                    Severity.WARNING,
                    IssueCategory.UPSTREAM_ANOMALY,
                    "FINREPORTING_ANOMALY",
                    f"{statement.value}: upstream anomaly {row.get('anomaly_type')} "
                    f"(score={row.get('anomaly_score')}): {str(row.get('anomaly_detail'))[:160]}",
                    statement,
                )
            for field, raw_value in row.items():
                canonical = FIELD_MAP.get(field)
                if canonical is None:
                    continue
                if raw_value is None or (isinstance(raw_value, float) and pd.isna(raw_value)):
                    continue
                try:
                    printed = Decimal(str(raw_value))
                    value = printed * unit_scale
                except Exception:  # noqa: BLE001
                    add_issue(
                        Severity.WARNING,
                        IssueCategory.NUMERIC_CONVERSION,
                        "FINREPORTING_BAD_NUMBER",
                        f"{statement.value}.{field}: {raw_value!r}",
                        statement,
                    )
                    continue
                unit = "per_share" if field in PER_SHARE else ("shares" if field in SHARES else "currency")
                cand = cands.get((_statement_tag(statement), field), {})
                tag = str(cand.get("tag") or field)
                ctx = str(cand.get("context_ref") or "")
                page_number = _find_page(pages, printed)
                loc = SourceLocation(
                    file=source_name,
                    page=page_number,
                    section_heading=f"{statement.value} (FinReporting {sheet})",
                )
                evidence = Evidence(
                    evidence_id=f"E-{_statement_tag(statement)}-{field}",
                    location=loc,
                    original_text=f"{tag} = {value} ({ctx or 'no context'})",
                    parser=f"finreporting.{market}.workbook",
                    extraction_method=ExtractionMethod.XBRL_FACT,
                    xbrl=XbrlFactDetail(
                        concept=tag,
                        context_ref=ctx or None,
                        unit_ref=str(cand.get("unit_ref") or "") or None,
                        decimals=(
                            int(cand["decimals"])
                            if cand.get("decimals") is not None and not pd.isna(cand.get("decimals"))
                            else None
                        ),
                        value_text=str(value),
                        period_start=period_start,
                        period_end=fy_end,
                        source_document=source_name,
                    ),
                )
                facts.append(
                    FinancialFact(
                        fact_id=f"FR-{_statement_tag(statement)}-{field}",
                        statement=statement,
                        canonical_name=canonical,
                        original_name=field,
                        value=value,
                        raw_value=printed,
                        raw_value_text=str(printed),
                        value_status=ValueStatus.PRESENT,
                        currency=None if unit != "currency" else currency,
                        unit=unit,
                        scale=unit_scale,
                        period_type=period_type,
                        period_start=period_start,
                        period_end=fy_end,
                        fiscal_year=fy_end.year,
                        period_label=f"FY{fy_end.year}" if period_start else fy_end.isoformat(),
                        is_comparative=False,
                        consolidation_scope=ConsolidationScope.CONSOLIDATED,
                        source=loc,
                        evidence=[evidence],
                        extraction_method=ExtractionMethod.XBRL_FACT,
                        mapping_method=MappingMethod.XBRL_CONCEPT,
                        mapping_confidence=0.95,
                        confidence=0.95,
                        notes=f"extracted by FinReporting ({market.upper()})",
                    )
                )

    doc = DocumentMeta(
        file=source_name,
        format=DocumentFormat.FINREPORTING,
        file_size_bytes=xlsx.stat().st_size,
        sha256=hashlib.sha256(xlsx.read_bytes()).hexdigest(),
        # Excel may store 002415 as 2415; prefer the symbol we were asked to read.
        company_name=(symbol or str(meta_row.get("symbol") or "")).strip() or None,
        company_name_source=f"finreporting:{market}",
        period_end=fy_end,
        fiscal_year=fy_end.year,
        fiscal_period=f"FY{fy_end.year}",
        currency_hint=currency,
        scale_hint=1,
        form_type=str(meta_row.get("form_type") or "annual report"),
    )
    return facts, issues, doc


__all__ = [
    "FIELD_MAP",
    "MARKETS",
    "FinReportingError",
    "MarketSpec",
    "resolve_cik",
    "run_extraction",
    "to_facts",
]
