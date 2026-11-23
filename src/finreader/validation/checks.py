"""Read-quality checks on facts produced by FinReporting.

No accounting judgements here: only "did we get a complete, self-consistent,
well-provenanced record of what the filing reported".
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from ..concepts import Taxonomy
from ..models import (
    DocumentMeta,
    ExtractionIssue,
    FinancialFact,
    IssueCategory,
    ResolutionAction,
    RunStatus,
    Severity,
    StatementType,
    ValueStatus,
)

REQUIRED = (
    StatementType.BALANCE_SHEET,
    StatementType.INCOME_STATEMENT,
    StatementType.CASH_FLOW_STATEMENT,
)


@dataclass
class Outcome:
    issues: list[ExtractionIssue] = field(default_factory=list)
    coverage: dict[str, float] = field(default_factory=dict)
    stats: dict[str, int] = field(default_factory=dict)

    @property
    def errors(self) -> list[ExtractionIssue]:
        return [i for i in self.issues if i.severity is Severity.ERROR]


class _Factory:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self, **kwargs) -> ExtractionIssue:
        self.n += 1
        return ExtractionIssue(issue_id=f"I{self.n:04d}", **kwargs)


def validate_facts(
    facts: list[FinancialFact],
    document: DocumentMeta,
    taxonomy: Taxonomy,
    *,
    min_coverage: float = 0.6,
) -> Outcome:
    out = Outcome()
    issue = _Factory()
    by_statement: dict[StatementType, list[FinancialFact]] = defaultdict(list)
    for fact in facts:
        by_statement[fact.statement].append(fact)

    for statement in REQUIRED:
        group = by_statement.get(statement, [])
        if not group:
            out.issues.append(
                issue(
                    stage="validate",
                    severity=Severity.ERROR,
                    category=IssueCategory.STATEMENT_MISSING,
                    code="STATEMENT_MISSING",
                    message=f"{statement.value}: no facts extracted",
                    statement=statement,
                    resolution_action=ResolutionAction.MANUAL_REVIEW,
                )
            )
            out.coverage[statement.value] = 0.0
            continue

        coverage = taxonomy.coverage(statement, {f.canonical_name for f in group if f.canonical_name})
        out.coverage[statement.value] = coverage
        if coverage < min_coverage:
            out.issues.append(
                issue(
                    stage="validate",
                    severity=Severity.WARNING,
                    category=IssueCategory.COVERAGE_LOW,
                    code="LOW_COVERAGE",
                    message=f"{statement.value}: only {coverage:.0%} of required concepts present",
                    statement=statement,
                )
            )

        currencies = {f.currency for f in group if f.currency}
        if len(currencies) > 1:
            out.issues.append(
                issue(
                    stage="validate",
                    severity=Severity.ERROR,
                    category=IssueCategory.CURRENCY_INCONSISTENT,
                    code="MULTIPLE_CURRENCIES",
                    message=f"{statement.value}: mixed currencies {sorted(currencies)}",
                    statement=statement,
                )
            )

        seen: dict[tuple, FinancialFact] = {}
        for fact in group:
            # provenance and arithmetic invariants
            if not fact.evidence or not fact.evidence[0].original_text.strip():
                out.issues.append(
                    issue(
                        stage="validate",
                        severity=Severity.ERROR,
                        category=IssueCategory.MISSING_EVIDENCE,
                        code="NO_EVIDENCE",
                        message=f"{fact.original_name}: no evidence text",
                        statement=statement,
                        fact_id=fact.fact_id,
                    )
                )
            if fact.value is not None and fact.raw_value is not None:
                if fact.value != fact.raw_value * fact.scale:
                    out.issues.append(
                        issue(
                            stage="validate",
                            severity=Severity.ERROR,
                            category=IssueCategory.NUMERIC_CONVERSION,
                            code="VALUE_ARITHMETIC",
                            message=f"{fact.original_name}: value != raw_value * scale",
                            statement=statement,
                            fact_id=fact.fact_id,
                        )
                    )
            key = (fact.canonical_name or fact.original_name, fact.period_end, fact.period_type)
            previous = seen.get(key)
            if previous is not None and previous.value != fact.value:
                out.issues.append(
                    issue(
                        stage="validate",
                        severity=Severity.ERROR,
                        category=IssueCategory.SOURCE_CONFLICT,
                        code="VALUE_CONFLICT",
                        message=(
                            f"{fact.original_name}: {previous.value} vs {fact.value} "
                            f"for {fact.period_end}"
                        ),
                        statement=statement,
                        fact_id=fact.fact_id,
                        resolution_action=ResolutionAction.MANUAL_REVIEW,
                    )
                )
            seen[key] = fact

    out.stats = {
        "facts_total": len(facts),
        "facts_present": sum(1 for f in facts if f.value_status is ValueStatus.PRESENT),
        "facts_missing": sum(1 for f in facts if f.value_status is ValueStatus.MISSING),
        "facts_not_applicable": sum(1 for f in facts if f.value_status is ValueStatus.NOT_APPLICABLE),
        "statements_found": len({f.statement for f in facts}),
        "issues_error": sum(1 for i in out.issues if i.severity is Severity.ERROR),
        "issues_warning": sum(1 for i in out.issues if i.severity is Severity.WARNING),
    }
    return out


def overall_status(facts: list[FinancialFact], out: Outcome) -> RunStatus:
    if not facts:
        return RunStatus.FAILED
    if out.errors:
        return RunStatus.PARTIAL
    if len({f.statement for f in facts}) < 3:
        return RunStatus.PARTIAL
    return RunStatus.SUCCESS


__all__ = ["Outcome", "REQUIRED", "overall_status", "validate_facts"]
