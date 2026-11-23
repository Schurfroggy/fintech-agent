"""Build ``schemas/mock_reader_result.json`` — a contract example for the Auditor team.

Everything here is fictional. The point is to exercise every awkward case at least
once: a reported 0, a not-applicable cell, a genuinely missing value, a conflict
with two evidence locations, an unmapped label, and open review items.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from finreader.models import (
    AuditorHints,
    ConsolidationScope,
    DocumentFormat,
    DocumentMeta,
    Evidence,
    ExtractionIssue,
    ExtractionMethod,
    FinancialFact,
    FinancialReport,
    FinancialStatement,
    IssueCategory,
    IssueStatus,
    LLMUsage,
    MappingMethod,
    NodeLog,
    PeriodType,
    PipelineInfo,
    ReaderConfigSnapshot,
    ReaderMetrics,
    ReaderResult,
    ReportPeriod,
    ResolutionAction,
    ReviewItem,
    ReviewReason,
    RunStatus,
    Severity,
    SourceLocation,
    StatementType,
    ValueStatus,
    XbrlFactDetail,
)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "schemas" / "mock_reader_result.json"

FILE = "example_annual_report_2025.pdf"


def ev(eid: str, page: int, row: int, text: str, table: str | None = None) -> Evidence:
    return Evidence(
        evidence_id=eid,
        location=SourceLocation(file=FILE, page=page, table_id=table, row_index=row, section_heading="CONSOLIDATED BALANCE SHEETS"),
        original_text=text,
        parser="pdfplumber.words@0.11",
        extraction_method=ExtractionMethod.PDF_TEXT_ROW if table is None else ExtractionMethod.PDF_TABLE,
    )


def _num(raw: str) -> Decimal | None:
    text = raw.strip()
    if text in {"", "-", "\u2014", "N/A"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    cleaned = text.strip("()").replace(",", "")
    value = Decimal(cleaned)
    return -value if negative else value


def fact(
    fid: str,
    statement: StatementType,
    original: str,
    canonical: str | None,
    value: str | None,
    raw: str,
    status: ValueStatus,
    period_type: PeriodType,
    period_end: date,
    page: int,
    row: int,
    *,
    period_start: date | None = None,
    evidence: list[Evidence] | None = None,
    mapping_method: MappingMethod = MappingMethod.EXACT_LABEL,
    confidence: float = 0.98,
    review: bool = False,
    reasons: list[str] | None = None,
    unit: str = "currency",
    scale: int = 1_000_000,
) -> FinancialFact:
    evidence = evidence or [ev(f"E-{fid}", page, row, f"{original} {raw}")]
    printed = _num(raw)
    value = str(printed * scale) if printed is not None else None
    raw_value = str(printed) if printed is not None else None
    return FinancialFact(
        fact_id=fid,
        statement=statement,
        canonical_name=canonical,
        original_name=original,
        value=value,
        raw_value_text=raw,
        raw_value=raw_value,
        value_status=status,
        currency="USD",
        unit=unit,
        scale=scale,
        period_type=period_type,
        period_start=period_start,
        period_end=period_end,
        fiscal_year=period_end.year,
        period_label=f"FY{period_end.year}" if period_start else period_end.isoformat(),
        is_comparative=False,
        consolidation_scope=ConsolidationScope.CONSOLIDATED,
        source=evidence[0].location,
        evidence=evidence,
        extraction_method=evidence[0].extraction_method,
        mapping_method=mapping_method if canonical else MappingMethod.UNMAPPED,
        mapping_confidence=confidence if canonical else 0.0,
        confidence=confidence,
        review_required=review,
        review_reasons=reasons or [],
    )


def main() -> None:
    bs_period = ReportPeriod(
        period_type=PeriodType.INSTANT,
        period_end=date(2025, 12, 31),
        fiscal_year=2025,
        label="2025-12-31",
        is_primary=True,
    )
    is_period = ReportPeriod(
        period_type=PeriodType.DURATION,
        period_start=date(2025, 1, 1),
        period_end=date(2025, 12, 31),
        fiscal_year=2025,
        label="FY2025",
        is_primary=True,
    )
    cf_period = ReportPeriod(
        period_type=PeriodType.DURATION,
        period_start=date(2025, 1, 1),
        period_end=date(2025, 12, 31),
        fiscal_year=2025,
        label="FY2025",
        is_primary=True,
    )

    conflict_ev = [
        ev("E-conflict-page9", 9, 4, "Total assets 500,000"),
        ev("E-conflict-page42", 42, 12, "Total assets 500,100", table="p42_t1"),
    ]
    bs_facts = [
        fact("F-001", StatementType.BALANCE_SHEET, "Cash and cash equivalents", "cash_and_cash_equivalents", "120000000.00", "120,000", ValueStatus.PRESENT, PeriodType.INSTANT, bs_period.period_end, 42, 3),
        fact("F-002", StatementType.BALANCE_SHEET, "Total current assets", "total_current_assets", "260000000.00", "260,000", ValueStatus.PRESENT, PeriodType.INSTANT, bs_period.period_end, 42, 9),
        fact(
            "F-003",
            StatementType.BALANCE_SHEET,
            "Total assets",
            "total_assets",
            "500000000.00",
            "500,000",
            ValueStatus.PRESENT,
            PeriodType.INSTANT,
            bs_period.period_end,
            42,
            12,
            evidence=conflict_ev,
            confidence=0.6,
            review=True,
            reasons=["source_conflict"],
        ),
        fact("F-004", StatementType.BALANCE_SHEET, "Total liabilities", "total_liabilities", "180000000.00", "180,000", ValueStatus.PRESENT, PeriodType.INSTANT, bs_period.period_end, 42, 20),
        fact("F-005", StatementType.BALANCE_SHEET, "Total stockholders' equity", "total_equity", "320000000.00", "320,000", ValueStatus.PRESENT, PeriodType.INSTANT, bs_period.period_end, 42, 26),
        fact("F-006", StatementType.BALANCE_SHEET, "Total liabilities and stockholders' equity", "total_liabilities_and_equity", "500000000.00", "500,000", ValueStatus.PRESENT, PeriodType.INSTANT, bs_period.period_end, 42, 27),
        fact("F-007", StatementType.BALANCE_SHEET, "Deferred revenue", None, "15000000.00", "15,000", ValueStatus.PRESENT, PeriodType.INSTANT, bs_period.period_end, 42, 16, confidence=0.0, review=True, reasons=["unmapped"]),
        fact("F-008", StatementType.BALANCE_SHEET, "Short-term investments", "short_term_investments", None, "-", ValueStatus.NOT_APPLICABLE, PeriodType.INSTANT, bs_period.period_end, 42, 5, review=False),
        fact("F-009", StatementType.BALANCE_SHEET, "Prepaid expenses and other current assets", "other_current_assets", None, "", ValueStatus.MISSING, PeriodType.INSTANT, bs_period.period_end, 42, 8, confidence=0.7, review=True, reasons=["missing_value"]),
    ]

    is_facts = [
        fact("F-101", StatementType.INCOME_STATEMENT, "Net revenues", "revenue", "900000000.00", "900,000", ValueStatus.PRESENT, PeriodType.DURATION, is_period.period_end, 44, 3, period_start=is_period.period_start),
        fact("F-102", StatementType.INCOME_STATEMENT, "Cost of revenues", "cost_of_revenue", "540000000.00", "540,000", ValueStatus.PRESENT, PeriodType.DURATION, is_period.period_end, 44, 4, period_start=is_period.period_start),
        fact("F-103", StatementType.INCOME_STATEMENT, "Operating income", "operating_income", "120000000.00", "120,000", ValueStatus.PRESENT, PeriodType.DURATION, is_period.period_end, 44, 12, period_start=is_period.period_start),
        fact("F-104", StatementType.INCOME_STATEMENT, "Net income", "net_income", "96000000.00", "96,000", ValueStatus.PRESENT, PeriodType.DURATION, is_period.period_end, 44, 20, period_start=is_period.period_start),
        fact("F-105", StatementType.INCOME_STATEMENT, "Basic earnings per share", "earnings_per_share_basic", "1.92", "1.92", ValueStatus.PRESENT, PeriodType.DURATION, is_period.period_end, 44, 23, period_start=is_period.period_start, unit="per_share", scale=1),
        fact("F-106", StatementType.INCOME_STATEMENT, "Effect of exchange rate changes on cash", None, "0", "0", ValueStatus.PRESENT, PeriodType.DURATION, is_period.period_end, 44, 25, period_start=is_period.period_start, confidence=0.0, review=True, reasons=["unmapped"]),
    ]

    cf_facts = [
        fact("F-201", StatementType.CASH_FLOW_STATEMENT, "Net cash provided by operating activities", "net_cash_from_operating_activities", "150000000.00", "150,000", ValueStatus.PRESENT, PeriodType.DURATION, cf_period.period_end, 46, 8, period_start=cf_period.period_start),
        fact("F-202", StatementType.CASH_FLOW_STATEMENT, "Net cash used in investing activities", "net_cash_from_investing_activities", "-60000000.00", "(60,000)", ValueStatus.PRESENT, PeriodType.DURATION, cf_period.period_end, 46, 15, period_start=cf_period.period_start),
        fact("F-203", StatementType.CASH_FLOW_STATEMENT, "Net cash used in financing activities", "net_cash_from_financing_activities", "-40000000.00", "(40,000)", ValueStatus.PRESENT, PeriodType.DURATION, cf_period.period_end, 46, 22, period_start=cf_period.period_start),
        fact("F-204", StatementType.CASH_FLOW_STATEMENT, "Effect of exchange rate changes on cash", "effect_of_exchange_rate_on_cash", "0.00", "0", ValueStatus.PRESENT, PeriodType.DURATION, cf_period.period_end, 46, 23, period_start=cf_period.period_start),
        fact("F-205", StatementType.CASH_FLOW_STATEMENT, "Cash and cash equivalents at end of period", "cash_end_of_period", "120000000.00", "120,000", ValueStatus.PRESENT, PeriodType.INSTANT, cf_period.period_end, 46, 26, period_start=None),
    ]

    statements = [
        FinancialStatement(
            statement=StatementType.BALANCE_SHEET,
            title="CONSOLIDATED BALANCE SHEETS",
            scope=ConsolidationScope.CONSOLIDATED,
            currency="USD",
            unit_label="$ in millions",
            scale=1_000_000,
            periods=[bs_period],
            page_numbers=[42],
            table_ids=["p42_t1"],
            facts=bs_facts,
            classification_method="pdf:title-regex+text-rows",
            classification_confidence=0.93,
        ),
        FinancialStatement(
            statement=StatementType.INCOME_STATEMENT,
            title="CONSOLIDATED STATEMENTS OF OPERATIONS",
            scope=ConsolidationScope.CONSOLIDATED,
            currency="USD",
            unit_label="$ in millions, except per share data",
            scale=1_000_000,
            periods=[is_period],
            page_numbers=[44],
            table_ids=[],
            facts=is_facts,
            classification_method="pdf:title-regex+text-rows",
            classification_confidence=0.93,
        ),
        FinancialStatement(
            statement=StatementType.CASH_FLOW_STATEMENT,
            title="CONSOLIDATED STATEMENTS OF CASH FLOWS",
            scope=ConsolidationScope.CONSOLIDATED,
            currency="USD",
            unit_label="$ in millions",
            scale=1_000_000,
            periods=[cf_period],
            page_numbers=[46],
            table_ids=[],
            facts=cf_facts,
            classification_method="pdf:title-regex+text-rows",
            classification_confidence=0.93,
        ),
    ]

    issues = [
        ExtractionIssue(
            issue_id="I0001",
            stage="validate",
            severity=Severity.ERROR,
            category=IssueCategory.SOURCE_CONFLICT,
            code="VALUE_CONFLICT",
            message="'Total assets' has conflicting values across sources: ['500000000.00']",
            statement=StatementType.BALANCE_SHEET,
            fact_id="F-003",
            location=conflict_ev[0].location,
            resolution_action=ResolutionAction.MANUAL_REVIEW,
            status=IssueStatus.AWAITING_REVIEW,
            attempt=1,
            details={"fact_ids": ["F-003"], "pages": [9, 42]},
        ),
        ExtractionIssue(
            issue_id="I0002",
            stage="validate",
            severity=Severity.WARNING,
            category=IssueCategory.MAPPING_UNRESOLVED,
            code="UNMAPPED_FACTS",
            message="2 facts have no canonical concept",
            resolution_action=ResolutionAction.NONE,
        ),
        ExtractionIssue(
            issue_id="I0003",
            stage="extract",
            severity=Severity.WARNING,
            category=IssueCategory.EXTRACTION_ERROR,
            code="ROW_INCOMPLETE",
            message="'Prepaid expenses and other current assets' has 1 amount but the statement has 2 period columns",
            statement=StatementType.BALANCE_SHEET,
            location=SourceLocation(file=FILE, page=42, row_index=8),
        ),
    ]

    review = [
        ReviewItem(
            review_id="R0001",
            reason=ReviewReason.SOURCE_CONFLICT,
            question="'Total assets' appears on page 9 (500,000) and page 42 (500,100). Which value is correct?",
            statement=StatementType.BALANCE_SHEET,
            fact_id="F-003",
            issue_ids=["I0001"],
            context={"pages": [9, 42], "values": ["500000000.00", "500100000.00"]},
        ),
        ReviewItem(
            review_id="R0002",
            reason=ReviewReason.UNMAPPED_CONCEPT,
            question="Which canonical concept (if any) does 'Deferred revenue' map to in balance_sheet?",
            statement=StatementType.BALANCE_SHEET,
            fact_id="F-007",
            issue_ids=["I0002"],
            candidates=["deferred_revenue", "accrued_liabilities"],
            context={"occurrences": 1, "page": 42},
        ),
        ReviewItem(
            review_id="R0003",
            reason=ReviewReason.NUMERIC_PARSE,
            question="'Effect of exchange rate changes on cash' is 0 in the income statement, which looks like a table misread. Confirm.",
            statement=StatementType.INCOME_STATEMENT,
            fact_id="F-106",
            status="open",
            context={"page": 44},
        ),
    ]

    docs_meta = DocumentMeta(
        file=FILE,
        format=DocumentFormat.PDF,
        file_size_bytes=2_345_678,
        sha256="0" * 64,
        page_count=120,
        company_name="Example Industries, Inc.",
        company_name_source="cover:exact name of registrant",
        ticker="EXMP",
        period_end=date(2025, 12, 31),
        fiscal_year=2025,
        fiscal_period="FY2025",
        currency_hint="USD",
        scale_hint=1_000_000,
        is_scanned=False,
        form_type="10-K",
    )

    facts_all = bs_facts + is_facts + cf_facts
    result = ReaderResult(
        run_id="20261123T120000-abc123",
        generated_at=datetime(2026, 11, 23, 12, 0, 0),
        status=RunStatus.PARTIAL,
        report=FinancialReport(
            report_id="REP-20261123T120000-abc123",
            document=docs_meta,
            company_name=docs_meta.company_name,
            fiscal_year=2025,
            periods=[bs_period, is_period],
            statements=statements,
        ),
        issues=issues,
        review_queue=review,
        metrics=ReaderMetrics(
            statements_found=3,
            statements_expected=3,
            facts_total=len(facts_all),
            facts_present=sum(1 for f in facts_all if f.value_status is ValueStatus.PRESENT),
            facts_missing=sum(1 for f in facts_all if f.value_status is ValueStatus.MISSING),
            facts_not_applicable=sum(1 for f in facts_all if f.value_status is ValueStatus.NOT_APPLICABLE),
            facts_unmapped=sum(1 for f in facts_all if f.canonical_name is None),
            facts_review_required=sum(1 for f in facts_all if f.review_required),
            duplicate_facts=0,
            source_conflicts=1,
            issues_error=1,
            issues_warning=2,
            coverage={"balance_sheet": 0.86, "income_statement": 0.75, "cash_flow_statement": 1.0},
            total_duration_ms=8420.0,
            stage_durations_ms={"load_document": 210.0, "parse_document": 5200.0, "classify_statements": 90.0, "extract_facts": 1600.0, "map_concepts": 60.0, "validate_extraction": 20.0, "export_result": 40.0},
        ),
        llm_usage=LLMUsage(calls=3, prompt_tokens=2400, completion_tokens=300, estimated_cost_usd=0.000978, model="deepseek-chat", provider="deepseek"),
        pipeline=PipelineInfo(
            graph_id=None,
            checkpointer="memory",
            nodes=[
                NodeLog(node="load_document", started_at=datetime(2026, 11, 23, 12, 0, 0), duration_ms=210.0, status="ok", message=None, counters={}),
                NodeLog(node="parse_document", started_at=datetime(2026, 11, 23, 12, 0, 1), duration_ms=5200.0, status="ok", message=None, counters={}),
                NodeLog(node="classify_statements", started_at=datetime(2026, 11, 23, 12, 0, 6), duration_ms=90.0, status="ok", message="statements: balance_sheet, cash_flow_statement, income_statement", counters={"blocks": 3}),
                NodeLog(node="extract_facts", started_at=datetime(2026, 11, 23, 12, 0, 6), duration_ms=1600.0, status="ok", message="20 facts extracted", counters={"facts": 20}),
                NodeLog(node="map_concepts", started_at=datetime(2026, 11, 23, 12, 0, 8), duration_ms=60.0, status="ok", message="18/20 mapped", counters={}),
                NodeLog(node="validate_extraction", started_at=datetime(2026, 11, 23, 12, 0, 8), duration_ms=20.0, status="ok", message="3 issues, 3 review items, route=manual_review", counters={"issues": 3, "review_items": 3}),
                NodeLog(node="export_result", started_at=datetime(2026, 11, 23, 12, 0, 8), duration_ms=40.0, status="ok", message="status=partial", counters={}),
            ],
            retries={"validate": 1},
        ),
        config=ReaderConfigSnapshot(
            use_llm=True,
            llm_model="deepseek-chat",
            llm_temperature=0.0,
            max_retries=2,
            fuzzy_threshold=0.86,
            min_mapping_confidence=0.75,
            review_mode="auto",
        ),
        auditor_hints=AuditorHints(
            periods_available=["2025-12-31", "FY2025"],
            statements_available=["balance_sheet", "income_statement", "cash_flow_statement"],
            partially_read=True,
            recommended_focus=["source_conflict", "unmapped_concept", "numeric_parse"],
        ),
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
