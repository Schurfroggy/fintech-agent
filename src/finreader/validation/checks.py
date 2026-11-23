"""Extraction Validator: read-quality checks only.

Explicitly *not* here: accounting identities (assets = liabilities + equity),
cross-statement articulation, ratio analysis, fraud/going-concern signals. Those
belong to the Auditor. The Reader only asks: did we read this faithfully?
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from ..mapping import CanonicalMapper
from ..models import (
    ConsolidationScope,
    DocumentMeta,
    ExtractionIssue,
    IssueStatus,
    FinancialFact,
    IssueCategory,
    ResolutionAction,
    ReviewItem,
    ReviewReason,
    RunStatus,
    Severity,
    StatementType,
    ValueStatus,
)
from ..documents.ir import StatementBlock

MAX_UNMAPPED_REVIEW_ITEMS = 25
REQUIRED_STATEMENTS = (StatementType.BALANCE_SHEET, StatementType.INCOME_STATEMENT, StatementType.CASH_FLOW_STATEMENT)


@dataclass
class ValidationOutcome:
    issues: list[ExtractionIssue] = field(default_factory=list)
    review_items: list[ReviewItem] = field(default_factory=list)
    coverage: dict[str, float] = field(default_factory=dict)
    stats: dict[str, int] = field(default_factory=dict)
    route: ResolutionAction = ResolutionAction.NONE

    @property
    def errors(self) -> list[ExtractionIssue]:
        return [i for i in self.issues if i.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[ExtractionIssue]:
        return [i for i in self.issues if i.severity is Severity.WARNING]


class _IssueFactory:
    def __init__(self) -> None:
        self._n = 0

    def make(self, **kwargs) -> ExtractionIssue:
        self._n += 1
        return ExtractionIssue(issue_id=f"I{self._n:04d}", **kwargs)


def validate_extraction(
    facts: list[FinancialFact],
    blocks: list[StatementBlock],
    document: DocumentMeta,
    mapper: CanonicalMapper,
    *,
    min_mapping_confidence: float = 0.75,
    min_coverage: float = 0.6,
    attempt: int = 0,
) -> ValidationOutcome:
    out = ValidationOutcome()
    f = _IssueFactory()
    file_name = document.file
    present_statements = {b.statement for b in blocks}

    # 1. three statements present -------------------------------------------------
    for stmt in REQUIRED_STATEMENTS:
        if stmt not in present_statements:
            out.issues.append(
                f.make(
                    stage="validate",
                    severity=Severity.ERROR,
                    category=IssueCategory.STATEMENT_MISSING,
                    code="STATEMENT_NOT_FOUND",
                    message=f"{stmt.value} was not located in the document",
                    statement=stmt,
                    resolution_action=ResolutionAction.RETRY_PARSE if attempt == 0 else ResolutionAction.MANUAL_REVIEW,
                    attempt=attempt,
                )
            )
            out.review_items.append(
                ReviewItem(
                    review_id=f"R{len(out.review_items) + 1:04d}",
                    reason=ReviewReason.MISSING_STATEMENT,
                    question=(
                        f"{stmt.value} could not be located. Is the statement present under an unusual "
                        "title, on an image-only page, or genuinely absent?"
                    ),
                    statement=stmt,
                    issue_ids=[out.issues[-1].issue_id],
                )
            )

    by_statement: dict[StatementType, list[FinancialFact]] = defaultdict(list)
    for fact in facts:
        by_statement[fact.statement].append(fact)

    # 2. per-statement checks ----------------------------------------------------
    for stmt, group in by_statement.items():
        if not group:
            continue
        block_periods = {b.statement: b for b in blocks}.get(stmt)
        allowed_periods = {(p.period_type, p.period_start, p.period_end) for p in block_periods.periods} if block_periods else set()
        currencies = {g.currency for g in group if g.currency}
        scales = {g.scale for g in group}

        if len(currencies) > 1:
            out.issues.append(
                f.make(
                    stage="validate",
                    severity=Severity.ERROR,
                    category=IssueCategory.CURRENCY_INCONSISTENT,
                    code="MULTIPLE_CURRENCIES",
                    message=f"{stmt.value}: multiple currencies in one statement: {sorted(currencies)}",
                    statement=stmt,
                    resolution_action=ResolutionAction.MANUAL_REVIEW,
                    details={"currencies": sorted(currencies)},
                )
            )
        if not currencies:
            out.issues.append(
                f.make(
                    stage="validate",
                    severity=Severity.WARNING,
                    category=IssueCategory.CURRENCY_INCONSISTENT,
                    code="CURRENCY_UNKNOWN",
                    message=f"{stmt.value}: no currency could be determined from the statement header",
                    statement=stmt,
                )
            )
        if len({s for s in scales if s > 1}) > 1:
            out.issues.append(
                f.make(
                    stage="validate",
                    severity=Severity.WARNING,
                    category=IssueCategory.UNIT_INCONSISTENT,
                    code="MULTIPLE_SCALES",
                    message=f"{stmt.value}: inconsistent unit scales within one statement: {sorted(scales)}",
                    statement=stmt,
                )
            )

        for fact in group:
            # 2a. period must be one the block declared
            key = (fact.period_type, fact.period_start, fact.period_end)
            if allowed_periods and key not in allowed_periods:
                out.issues.append(
                    f.make(
                        stage="validate",
                        severity=Severity.WARNING,
                        category=IssueCategory.PERIOD_INCONSISTENT,
                        code="PERIOD_NOT_IN_HEADER",
                        message=(
                            f"{stmt.value}: '{fact.original_name}' period {fact.period_end} "
                            "does not match any column header"
                        ),
                        statement=stmt,
                        fact_id=fact.fact_id,
                        location=fact.source,
                    )
                )
            # 2b. numeric conversion failures
            if fact.value_status is ValueStatus.AMBIGUOUS:
                out.issues.append(
                    f.make(
                        stage="validate",
                        severity=Severity.ERROR,
                        category=IssueCategory.NUMERIC_CONVERSION,
                        code="AMOUNT_UNPARSED",
                        message=f"could not convert '{fact.raw_value_text}' to a number",
                        statement=stmt,
                        fact_id=fact.fact_id,
                        location=fact.source,
                        resolution_action=ResolutionAction.RETRY_EXTRACT if attempt == 0 else ResolutionAction.MANUAL_REVIEW,
                    )
                )
                out.review_items.append(
                    ReviewItem(
                        review_id=f"R{len(out.review_items) + 1:04d}",
                        reason=ReviewReason.NUMERIC_PARSE,
                        question=f"What is the correct amount for '{fact.original_name}' (printed: {fact.raw_value_text!r})?",
                        statement=stmt,
                        fact_id=fact.fact_id,
                        context={"raw_value_text": fact.raw_value_text, "page": fact.source.page},
                    )
                )
            # 2c. evidence must be locatable
            if not fact.evidence[0].original_text.strip():
                out.issues.append(
                    f.make(
                        stage="validate",
                        severity=Severity.ERROR,
                        category=IssueCategory.MISSING_EVIDENCE,
                        code="EMPTY_EVIDENCE",
                        message=f"'{fact.original_name}' has no original text in its evidence",
                        statement=stmt,
                        fact_id=fact.fact_id,
                        location=fact.source,
                    )
                )
            if document.format.value == "pdf" and fact.source.page is None:
                out.issues.append(
                    f.make(
                        stage="validate",
                        severity=Severity.ERROR,
                        category=IssueCategory.MISSING_EVIDENCE,
                        code="MISSING_PAGE",
                        message=f"'{fact.original_name}' has no page reference",
                        statement=stmt,
                        fact_id=fact.fact_id,
                    )
                )
            # 2d. mapping status
            if fact.canonical_name is None:
                continue
            if fact.mapping_confidence < min_mapping_confidence:
                out.issues.append(
                    f.make(
                        stage="validate",
                        severity=Severity.WARNING,
                        category=IssueCategory.MAPPING_LOW_CONFIDENCE,
                        code="LOW_MAPPING_CONFIDENCE",
                        message=(
                            f"'{fact.original_name}' -> {fact.canonical_name} with confidence "
                            f"{fact.mapping_confidence:.2f}"
                        ),
                        statement=stmt,
                        fact_id=fact.fact_id,
                        location=fact.source,
                    )
                )

        # 2e. duplicates and source conflicts
        groups: dict[tuple, list[FinancialFact]] = defaultdict(list)
        for fact in group:
            groups[fact.dedupe_key()].append(fact)
        for key, dupes in groups.items():
            if len(dupes) < 2:
                continue
            values = {str(d.value) for d in dupes}
            numeric = [d.value for d in dupes if d.value is not None]
            tolerance = _precision_tolerance(dupes)
            within_precision = (
                len(numeric) == len(dupes)
                and bool(numeric)
                and (max(numeric) - min(numeric)) <= tolerance
            )
            if len(values) == 1 or within_precision:
                out.issues.append(
                    f.make(
                        stage="validate",
                        severity=Severity.INFO,
                        category=IssueCategory.DUPLICATE_FACT,
                        code="DUPLICATE_FACT",
                        message=f"'{dupes[0].original_name}' extracted {len(dupes)} times with identical values",
                        statement=stmt,
                        fact_id=dupes[0].fact_id,
                        location=dupes[0].source,
                        details={"fact_ids": [d.fact_id for d in dupes]},
                    )
                )
            else:
                out.issues.append(
                    f.make(
                        stage="validate",
                        severity=Severity.ERROR,
                        category=IssueCategory.SOURCE_CONFLICT,
                        code="VALUE_CONFLICT",
                        message=(
                            f"'{dupes[0].original_name}' has conflicting values across sources: "
                            f"{sorted(values)}"
                        ),
                        statement=stmt,
                        fact_id=dupes[0].fact_id,
                        location=dupes[0].source,
                        resolution_action=ResolutionAction.MANUAL_REVIEW,
                        details={"fact_ids": [d.fact_id for d in dupes], "values": sorted(values)},
                    )
                )
                out.review_items.append(
                    ReviewItem(
                        review_id=f"R{len(out.review_items) + 1:04d}",
                        reason=ReviewReason.SOURCE_CONFLICT,
                        question=(
                            f"'{dupes[0].original_name}' appears {len(dupes)} times with different values "
                            f"{sorted(values)}. Which is correct?"
                        ),
                        statement=stmt,
                        fact_id=dupes[0].fact_id,
                        context={"fact_ids": [d.fact_id for d in dupes], "pages": [d.source.page for d in dupes]},
                    )
                )

        # 2f. coverage of required concepts
        present_names = {g.canonical_name for g in group if g.canonical_name}
        coverage = mapper.taxonomy.coverage(stmt, present_names)
        out.coverage[stmt.value] = coverage
        if coverage < min_coverage:
            out.issues.append(
                f.make(
                    stage="validate",
                    severity=Severity.WARNING,
                    category=IssueCategory.COVERAGE_LOW,
                    code="LOW_COVERAGE",
                    message=f"{stmt.value}: only {coverage:.0%} of required concepts found",
                    statement=stmt,
                )
            )
            out.review_items.append(
                ReviewItem(
                    review_id=f"R{len(out.review_items) + 1:04d}",
                    reason=ReviewReason.LOW_COVERAGE,
                    question=(
                        f"Only {coverage:.0%} of the required {stmt.value} concepts were read. "
                        "Was part of the statement missed (image, continuation page, unusual label)?"
                    ),
                    statement=stmt,
                )
            )

    # 3. unmapped facts -> review (grouped to avoid flooding the queue) ----------
    unmapped: dict[tuple[StatementType, str], list[FinancialFact]] = defaultdict(list)
    for fact in facts:
        if fact.canonical_name is None:
            unmapped[(fact.statement, fact.original_name)].append(fact)
    if unmapped:
        out.issues.append(
            f.make(
                stage="validate",
                severity=Severity.WARNING,
                category=IssueCategory.MAPPING_UNRESOLVED,
                code="UNMAPPED_FACTS",
                message=f"{sum(len(v) for v in unmapped.values())} facts have no canonical concept",
                resolution_action=ResolutionAction.NONE,
                details={"distinct_labels": len(unmapped)},
            )
        )
    for (stmt, label), group in list(unmapped.items())[:MAX_UNMAPPED_REVIEW_ITEMS]:
        out.review_items.append(
            ReviewItem(
                review_id=f"R{len(out.review_items) + 1:04d}",
                reason=ReviewReason.UNMAPPED_CONCEPT,
                question=f"Which canonical concept (if any) does '{label}' map to in {stmt.value}?",
                statement=stmt,
                fact_id=group[0].fact_id,
                context={
                    "occurrences": len(group),
                    "values": [str(g.value) for g in group[:3]],
                    "page": group[0].source.page,
                },
                candidates=[
                    name for name, _score in mapper.map_label(label, stmt).candidates[:5]
                ],
            )
        )

    # 4. cross-statement period alignment ---------------------------------------
    ends = {
        stmt: max((g.period_end for g in group), default=None)
        for stmt, group in by_statement.items()
    }
    bs_end = ends.get(StatementType.BALANCE_SHEET)
    if bs_end is not None:
        for stmt in (StatementType.INCOME_STATEMENT, StatementType.CASH_FLOW_STATEMENT):
            other = ends.get(stmt)
            if other is not None and abs((other - bs_end).days) > 5:
                out.issues.append(
                    f.make(
                        stage="validate",
                        severity=Severity.WARNING,
                        category=IssueCategory.PERIOD_INCONSISTENT,
                        code="STATEMENT_PERIOD_MISMATCH",
                        message=(
                            f"balance sheet ends {bs_end} but {stmt.value} ends {other}; "
                            "period columns may be misaligned"
                        ),
                        statement=stmt,
                    )
                )

    # 5. scope sanity ------------------------------------------------------------
    scopes = {b.scope for b in blocks}
    if ConsolidationScope.CONSOLIDATED in scopes and ConsolidationScope.PARENT_ONLY in scopes:
        out.issues.append(
            f.make(
                stage="validate",
                severity=Severity.WARNING,
                category=IssueCategory.STATEMENT_AMBIGUOUS,
                code="MIXED_SCOPES",
                message="both consolidated and parent-only statements were detected; check statement selection",
            )
        )

    out.stats = _stats(facts, out.issues)
    out.route = _route(out, attempt)
    return out


def _precision_tolerance(facts: list[FinancialFact]) -> Decimal:
    """Half a unit in the coarsest ``decimals`` among the facts (XBRL precision)."""
    tol = Decimal(0)
    for fact in facts:
        for ev in fact.evidence:
            if ev.xbrl and ev.xbrl.decimals is not None:
                tol = max(tol, Decimal(10) ** (-ev.xbrl.decimals) / 2)
    return tol


def _stats(facts: list[FinancialFact], issues: list[ExtractionIssue]) -> dict[str, int]:
    return {
        "facts_total": len(facts),
        "facts_present": sum(1 for f in facts if f.value_status is ValueStatus.PRESENT),
        "facts_missing": sum(1 for f in facts if f.value_status is ValueStatus.MISSING),
        "facts_not_applicable": sum(1 for f in facts if f.value_status is ValueStatus.NOT_APPLICABLE),
        "facts_unmapped": sum(1 for f in facts if f.canonical_name is None),
        "facts_review_required": sum(1 for f in facts if f.review_required),
        "issues_error": sum(1 for i in issues if i.severity is Severity.ERROR),
        "issues_warning": sum(1 for i in issues if i.severity is Severity.WARNING),
        "duplicate_facts": sum(1 for i in issues if i.category is IssueCategory.DUPLICATE_FACT),
        "source_conflicts": sum(1 for i in issues if i.category is IssueCategory.SOURCE_CONFLICT),
    }


def _route(out: ValidationOutcome, attempt: int) -> ResolutionAction:
    """Decide the next graph hop from the issue set (bounded by ``attempt``)."""
    actions = {i.resolution_action for i in out.issues if i.severity is Severity.ERROR}
    if attempt == 0 and ResolutionAction.RETRY_PARSE in actions:
        return ResolutionAction.RETRY_PARSE
    if attempt <= 1 and ResolutionAction.RETRY_EXTRACT in actions:
        return ResolutionAction.RETRY_EXTRACT
    if out.review_items:
        return ResolutionAction.MANUAL_REVIEW
    if out.errors:
        return ResolutionAction.ABORT
    return ResolutionAction.NONE


def _open_errors(issues: list[ExtractionIssue]) -> list[ExtractionIssue]:
    return [i for i in issues if i.severity is Severity.ERROR and i.status is not IssueStatus.RESOLVED]


def overall_status(
    blocks: list[StatementBlock],
    facts: list[FinancialFact],
    out: ValidationOutcome,
    *,
    review_pending: bool = False,
    failed: bool = False,
) -> RunStatus:
    if failed or not facts:
        return RunStatus.FAILED
    if review_pending:
        return RunStatus.AWAITING_REVIEW
    present = {b.statement for b in blocks}
    if not set(REQUIRED_STATEMENTS).issubset(present):
        return RunStatus.PARTIAL
    open_errors = _open_errors(out.issues)
    open_reviews = [r for r in out.review_items if r.status == "open"]
    if open_errors or open_reviews or any(f.value_status is ValueStatus.AMBIGUOUS for f in facts):
        return RunStatus.PARTIAL
    return RunStatus.SUCCESS


__all__ = ["REQUIRED_STATEMENTS", "ValidationOutcome", "overall_status", "validate_extraction"]
