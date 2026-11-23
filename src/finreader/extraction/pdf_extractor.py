"""PDF rows -> FinancialFact objects (no canonical mapping yet)."""

from __future__ import annotations

import hashlib
import re
from datetime import date
from decimal import Decimal

from ..documents.ir import ParsedDocument, Row, StatementBlock
from ..models import (
    Evidence,
    ExtractionIssue,
    ExtractionMethod,
    FinancialFact,
    IssueCategory,
    IssueStatus,
    ResolutionAction,
    Severity,
    SourceLocation,
    StatementType,
    ValueStatus,
)
from .numbers import scale_value

_NON_LINE_LABELS = {
    "total",
    "see accompanying notes",
    "the accompanying notes are an integral part of these consolidated financial statements",
}
_PAGE_NOISE = re.compile(r"^(page\s*)?\d+$", re.I)


def _fact_id(*parts: object) -> str:
    raw = "|".join(str(p) for p in parts)
    return "F" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def infer_unit(label: str, statement: StatementType) -> str:
    low = label.lower()
    if "per share" in low or "per common share" in low or re.search(r"\beps\b", low):
        return "per_share"
    if "weighted average" in low or "shares outstanding" in low or "shares used" in low:
        return "shares"
    return "currency"


_YEAR_ROW = range(1900, 2101)


def _is_header_row(row: Row) -> bool:
    """A column-header row such as 'December 31, 2025 2024' is not a line item."""
    if not row.amounts:
        return False
    for amount in row.amounts:
        if amount.value is None:
            return False
        if amount.value != int(amount.value) or int(amount.value) not in _YEAR_ROW:
            return False
    return len(row.label) <= 40


def _is_line_item(row: Row) -> bool:
    label = row.label.strip()
    if _is_header_row(row):
        return False
    if not label:
        return False
    if label.lower() in _NON_LINE_LABELS:
        return False
    if _PAGE_NOISE.match(label):
        return False
    if len(label) < 2:
        return False
    letters = sum(c.isalpha() for c in label)
    if letters < 2:
        return False
    return True


def extract_pdf_facts(
    parsed: ParsedDocument,
    blocks: list[StatementBlock],
    file_name: str,
    *,
    parser_version: str = "0.1.0",
) -> tuple[list[FinancialFact], list[ExtractionIssue]]:
    facts: list[FinancialFact] = []
    issues: list[ExtractionIssue] = []

    for block in blocks:
        if not block.periods:
            issues.append(
                ExtractionIssue(
                    issue_id=f"I{len(issues) + 1:04d}",
                    stage="extract",
                    severity=Severity.ERROR,
                    category=IssueCategory.PERIOD_MISALIGNED,
                    code="NO_PERIODS_RESOLVED",
                    message=f"{block.statement.value}: no period could be resolved from the header",
                    statement=block.statement,
                    resolution_action=ResolutionAction.MANUAL_REVIEW,
                    location=SourceLocation(file=file_name, page=block.page_start),
                )
            )
            continue

        n_columns = len(block.periods)
        for row in block.rows:
            if not _is_line_item(row):
                continue
            if 0 < len(row.amounts) < n_columns:
                issues.append(
                    ExtractionIssue(
                        issue_id=f"I{len(issues) + 1:04d}",
                        stage="extract",
                        severity=Severity.WARNING,
                        category=IssueCategory.EXTRACTION_ERROR,
                        code="ROW_INCOMPLETE",
                        message=(
                            f"'{row.label}' has {len(row.amounts)} amount(s) but the statement has "
                            f"{n_columns} period columns; the missing cell may be a blank, a dash "
                            "rendered as a glyph, or a parsing gap"
                        ),
                        statement=block.statement,
                        location=SourceLocation(file=file_name, page=row.page, row_index=row.row_index),
                    )
                )
            for amount in row.amounts:
                column = amount.column_index or 0
                if column >= len(block.periods):
                    period = block.periods[min(column, len(block.periods) - 1)]
                    issues.append(
                        ExtractionIssue(
                            issue_id=f"I{len(issues) + 1:04d}",
                            stage="extract",
                            severity=Severity.WARNING,
                            category=IssueCategory.PERIOD_MISALIGNED,
                            code="COLUMN_OUT_OF_RANGE",
                            message=(
                                f"row '{row.label}' has amount in column {column} "
                                f"but only {len(block.periods)} periods were resolved"
                            ),
                            statement=block.statement,
                            location=SourceLocation(file=file_name, page=row.page, row_index=row.row_index),
                            attempt=0,
                        )
                    )
                else:
                    period = block.periods[column]

                unit = infer_unit(row.label, block.statement)
                effective_scale = 1 if unit in {"per_share", "shares"} else block.scale
                value = scale_value(amount.value, effective_scale) if amount.status is ValueStatus.PRESENT else None

                method = ExtractionMethod.PDF_TABLE if row.table_id else ExtractionMethod.PDF_TEXT_ROW
                parser = "pdfplumber.find_tables@0.11" if row.table_id else "pdfplumber.words@0.11"
                location = SourceLocation(
                    file=file_name,
                    page=row.page,
                    table_id=row.table_id,
                    row_index=row.row_index,
                    column_index=column,
                    line_index=row.line_index,
                    section_heading=block.title,
                    bbox=row.bbox,
                )
                evidence = Evidence(
                    evidence_id="E" + hashlib.sha1(f"{location}|{amount.text}".encode()).hexdigest()[:10],
                    location=location,
                    original_text=row.text,
                    parser=parser,
                    extraction_method=method,
                )

                confidence = 0.9
                notes: list[str] = []
                if "derived by subtracting" in " ".join(block.notes):
                    confidence -= 0.15
                    notes.append("period derived, not printed")
                if "assumed 12-31" in " ".join(block.notes):
                    confidence -= 0.1
                    notes.append("period month/day assumed")
                if len(row.label) < 5:
                    confidence -= 0.2
                if amount.status is ValueStatus.AMBIGUOUS:
                    confidence -= 0.4
                    notes.append("amount could not be parsed")

                review_reasons: list[str] = []
                if confidence < 0.75:
                    review_reasons.append("low_extraction_confidence")
                if amount.status is ValueStatus.AMBIGUOUS:
                    review_reasons.append("numeric_parse")

                facts.append(
                    FinancialFact(
                        fact_id=_fact_id(file_name, row.page, row.row_index, row.label, period.period_end, column),
                        statement=block.statement,
                        canonical_name=None,
                        original_name=row.label,
                        value=value,
                        raw_value=amount.value if amount.status is ValueStatus.PRESENT else None,
                        raw_value_text=amount.text,
                        value_status=amount.status,
                        currency=block.currency,
                        unit=unit,
                        scale=effective_scale,
                        period_type=period.period_type,
                        period_start=period.period_start,
                        period_end=period.period_end,
                        fiscal_year=period.fiscal_year,
                        period_label=period.label,
                        is_comparative=not period.is_primary,
                        consolidation_scope=block.scope,
                        source=location,
                        evidence=[evidence],
                        extraction_method=method,
                        confidence=round(max(confidence, 0.0), 3),
                        review_required=bool(review_reasons),
                        review_reasons=review_reasons,
                        notes="; ".join(notes) or None,
                    )
                )

    facts.sort(key=lambda f: (f.statement.value, f.period_end, f.original_name.lower()))
    return facts, issues


__all__ = ["extract_pdf_facts", "infer_unit"]
