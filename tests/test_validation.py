"""Extraction Validator: conflicts, duplicates, coverage, routing."""

from __future__ import annotations

from datetime import date

from finreader.documents.ir import StatementBlock
from finreader.mapping import CanonicalMapper
from finreader.models import (
    ConsolidationScope,
    DocumentFormat,
    DocumentMeta,
    Evidence,
    ExtractionMethod,
    FinancialFact,
    IssueCategory,
    PeriodType,
    ResolutionAction,
    ReviewReason,
    SourceLocation,
    StatementType,
    ValueStatus,
)
from finreader.validation.checks import validate_extraction

FILE = "a.pdf"


def doc() -> DocumentMeta:
    return DocumentMeta(
        file=FILE,
        format=DocumentFormat.PDF,
        file_size_bytes=10,
        sha256="a" * 64,
        page_count=1,
    )


def fact(fid: str, name: str, value: str | None, page: int, canonical: str | None, statement=StatementType.BALANCE_SHEET) -> FinancialFact:
    ev = Evidence(
        evidence_id="E" + fid,
        location=SourceLocation(file=FILE, page=page),
        original_text=f"{name} {value}",
        parser="test",
        extraction_method=ExtractionMethod.PDF_TEXT_ROW,
    )
    return FinancialFact(
        fact_id=fid,
        statement=statement,
        canonical_name=canonical,
        original_name=name,
        value=value,
        raw_value_text=str(value),
        value_status=ValueStatus.PRESENT if value is not None else ValueStatus.MISSING,
        currency="USD",
        unit="currency",
        scale=1,
        period_type=PeriodType.INSTANT,
        period_end=date(2025, 12, 31),
        consolidation_scope=ConsolidationScope.CONSOLIDATED,
        source=ev.location,
        evidence=[ev],
        extraction_method=ExtractionMethod.PDF_TEXT_ROW,
        mapping_confidence=0.9,
    )


def blocks() -> list[StatementBlock]:
    return [
        StatementBlock(
            statement=StatementType.BALANCE_SHEET,
            title="CONSOLIDATED BALANCE SHEETS",
            page_start=1,
            page_end=1,
            periods=[
                type("P", (), {"period_type": PeriodType.INSTANT, "period_start": None, "period_end": date(2025, 12, 31)})
            ],
            currency="USD",
            scale=1,
            scope=ConsolidationScope.CONSOLIDATED,
        )
    ]


def test_conflicting_values_raise_error_and_review_item() -> None:
    facts = [
        fact("F1", "Total assets", "100", 1, "total_assets"),
        fact("F2", "Total assets", "120", 2, "total_assets"),
    ]
    out = validate_extraction(facts, blocks(), doc(), CanonicalMapper(), attempt=1)
    assert any(i.category is IssueCategory.SOURCE_CONFLICT for i in out.issues)
    assert any(r.reason is ReviewReason.SOURCE_CONFLICT for r in out.review_items)
    assert out.route is ResolutionAction.MANUAL_REVIEW


def test_identical_duplicates_are_only_informational() -> None:
    facts = [
        fact("F1", "Total assets", "100", 1, "total_assets"),
        fact("F1b", "Total assets", "100", 1, "total_assets"),
    ]
    out = validate_extraction(facts, blocks(), doc(), CanonicalMapper())
    dupes = [i for i in out.issues if i.category is IssueCategory.DUPLICATE_FACT]
    assert dupes and dupes[0].severity.value == "info"


def test_unmapped_facts_are_sent_to_review_not_guessed() -> None:
    facts = [fact("F1", "Deferred revenue", "10", 1, None)]
    out = validate_extraction(facts, blocks(), doc(), CanonicalMapper())
    unmapped = [r for r in out.review_items if r.reason is ReviewReason.UNMAPPED_CONCEPT]
    assert unmapped
    assert unmapped[0].candidates  # suggestions, not decisions


def test_missing_statement_is_reported_once() -> None:
    facts = [fact("F1", "Total assets", "100", 1, "total_assets")]
    out = validate_extraction(facts, blocks(), doc(), CanonicalMapper())
    missing = [i for i in out.issues if i.code == "STATEMENT_NOT_FOUND"]
    assert {i.statement for i in missing} == {
        StatementType.INCOME_STATEMENT,
        StatementType.CASH_FLOW_STATEMENT,
    }


def test_low_coverage_triggers_review() -> None:
    facts = [fact("F1", "Total assets", "100", 1, "total_assets")]
    out = validate_extraction(facts, blocks(), doc(), CanonicalMapper())
    assert out.coverage["balance_sheet"] < 0.6
    assert any(r.reason is ReviewReason.LOW_COVERAGE for r in out.review_items)


def test_currency_missing_is_a_warning_not_a_fabrication() -> None:
    f = fact("F1", "Total assets", "100", 1, "total_assets")
    f = f.model_copy(update={"currency": None})
    out = validate_extraction([f], blocks(), doc(), CanonicalMapper())
    assert any(i.code == "CURRENCY_UNKNOWN" for i in out.issues)
    assert out.stats["facts_total"] == 1
