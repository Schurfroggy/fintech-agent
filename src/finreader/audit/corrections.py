"""Apply discrepancies that can be resolved against the matched filing cell."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..concepts import Taxonomy
from ..export.result_builder import periods_from_facts
from ..filing_source import PdfSource, SecHtmlSource
from ..models import (
    Evidence,
    ExtractionIssue,
    ExtractionMethod,
    FinancialFact,
    PeriodType,
    ReaderResult,
    Severity,
    SourceLocation,
    ValueStatus,
)
from ..validation.checks import overall_status, validate_facts
from .checks import check_fact, disclosed_period, reader_basis, reader_currency
from .filing import Filing, decimal_token
from .models import Cell, Finding
from .sec_filing import SecHtmlFiling


@dataclass(frozen=True)
class FactCorrection:
    fact: FinancialFact
    changes: dict[str, tuple[object, object]]


def correct_fact(
    fact: FinancialFact,
    finding: Finding,
    cell: Cell | None,
    filing: Filing | SecHtmlFiling,
    source: PdfSource | SecHtmlSource,
) -> FactCorrection | None:
    if finding.status != "difference" or cell is None:
        return None
    if isinstance(filing, SecHtmlFiling) and not filing.can_correct(fact.original_name):
        return None

    before = fact.model_dump(mode="json")
    kind, start_text, end_text = disclosed_period(filing, cell)
    end = date.fromisoformat(end_text) if end_text is not None else fact.period_end
    start = date.fromisoformat(start_text) if start_text is not None else fact.period_start
    if kind == "instant":
        start = None
    elif start_text is None and (kind != fact.period_type or end != fact.period_end or start is None):
        return None
    if end.year != cell.year or (start is not None and start > end):
        return None

    raw, scale = reader_basis(filing, cell)
    fields: dict[str, object] = {
        "value": cell.value,
        "raw_value": raw,
        "value_status": ValueStatus.PRESENT,
        "unit": cell.unit,
        "currency": reader_currency(cell, before),
        "scale": scale,
        "period_type": PeriodType(kind),
        "period_start": start,
        "period_end": end,
    }
    if decimal_token(fact.raw_value_text) != raw:
        fields["raw_value_text"] = cell.raw_text if cell.raw_text is not None else format(raw, "f")
    if end_text is not None and (end != fact.period_end or fact.fiscal_year not in {None, cell.year}):
        fields["fiscal_year"] = cell.year
    if kind != fact.period_type or end != fact.period_end or "fiscal_year" in fields:
        fields["period_label"] = f"FY{cell.year}" if kind == "duration" else end.isoformat()

    updates = {name: value for name, value in fields.items() if getattr(fact, name) != value}
    if not updates:
        return None

    ref = cell.evidence
    method = ExtractionMethod.PDF_TEXT_ROW if isinstance(source, PdfSource) else ExtractionMethod.IXBRL_FACT
    location = SourceLocation(
        file=source.path.name,
        section_heading=ref.section,
        page=ref.page if method == ExtractionMethod.PDF_TEXT_ROW else None,
        line_index=ref.line - 1 if method == ExtractionMethod.PDF_TEXT_ROW else None,
    )
    evidence = Evidence(
        evidence_id=f"E-audit-{ref.id}",
        location=location,
        original_text=ref.text,
        parser="finreader.audit.filing" if isinstance(source, PdfSource) else "finreader.audit.sec_filing",
        extraction_method=method,
        xbrl=cell.xbrl,
        notes=f"复核原件锚点 #{ref.anchor}" if ref.anchor else "按原件主表复核",
    )
    payload = fact.model_dump()
    payload.update(updates, source=location, evidence=[evidence], extraction_method=method)
    amended = FinancialFact.model_validate(payload)
    after = amended.model_dump(mode="json")
    check, _ = check_fact(filing, after)
    if check.status != "verified":
        return None
    return FactCorrection(amended, {name: (before[name], after[name]) for name in updates})


def _merge_validation_issues(
    previous: list[ExtractionIssue], fresh: list[ExtractionIssue]
) -> list[ExtractionIssue]:
    issues = [item for item in previous if item.stage != "validate"]
    existing = {
        (item.code, item.statement, item.fact_id): item.issue_id
        for item in previous if item.stage == "validate"
    }
    used = {item.issue_id for item in issues}
    for item in fresh:
        issue_id = existing.get((item.code, item.statement, item.fact_id), f"AUDIT-{item.issue_id}")
        if issue_id in used:
            issue_id = f"AUDIT-{item.issue_id}"
        while issue_id in used:
            issue_id += "-1"
        used.add(issue_id)
        issues.append(item.model_copy(update={"issue_id": issue_id}))
    return issues


def apply_corrections(
    reader: ReaderResult, corrections: dict[str, FactCorrection], taxonomy: Taxonomy
) -> ReaderResult:
    if not corrections:
        return reader

    statements = []
    facts = []
    for statement in reader.report.statements:
        group = [corrections[fact.fact_id].fact if fact.fact_id in corrections else fact for fact in statement.facts]
        group.sort(key=lambda fact: (fact.period_end, fact.original_name.lower()), reverse=True)
        facts.extend(group)
        values = {"facts": group, "periods": periods_from_facts(group)}
        if group:
            values["scale"] = group[0].scale
            values["currency"] = next((fact.currency for fact in group if fact.currency), None)
        statements.append(statement.model_copy(update=values))

    document = reader.report.document
    primary_dates = {fact.period_end for fact in facts if not fact.is_comparative}
    if len(primary_dates) == 1 and any("period_end" in change.changes for change in corrections.values()):
        end = primary_dates.pop()
        document = document.model_copy(update={
            "period_end": end, "fiscal_year": end.year, "fiscal_period": f"FY{end.year}",
        })

    periods = periods_from_facts(facts)
    period_type_order = {
        kind: index
        for index, kind in enumerate(dict.fromkeys(period.period_type for period in reader.report.periods))
    }
    periods.sort(key=lambda period: (
        -period.period_end.toordinal(),
        period_type_order.get(period.period_type, len(period_type_order)),
    ))
    report = reader.report.model_copy(update={
        "document": document, "fiscal_year": document.fiscal_year, "periods": periods,
        "statements": statements,
    })
    validation = validate_facts(facts, document, taxonomy)
    issues = _merge_validation_issues(reader.issues, validation.issues)
    surviving_ids = {issue.issue_id for issue in issues}
    removed_ids = {issue.issue_id for issue in reader.issues} - surviving_ids
    review_queue = []
    for item in reader.review_queue:
        linked = [issue_id for issue_id in item.issue_ids if issue_id not in removed_ids]
        changes = {"issue_ids": linked}
        if item.status == "open" and item.issue_ids and not linked:
            changes.update(status="resolved", resolution="原件修正后重新校验通过", resolved_by="audit")
        review_queue.append(item.model_copy(update=changes))

    metrics = reader.metrics.model_copy(update={
        **validation.stats,
        "coverage": validation.coverage,
        "source_conflicts": sum(issue.code == "VALUE_CONFLICT" for issue in issues),
        "issues_error": sum(issue.severity == Severity.ERROR for issue in issues),
        "issues_warning": sum(issue.severity == Severity.WARNING for issue in issues),
    })
    hints = reader.auditor_hints.model_copy(update={
        "periods_available": [period.label for period in periods],
        "recommended_focus": [issue.code for issue in issues if issue.severity == Severity.ERROR][:10],
    })
    updated = reader.model_copy(update={
        "report": report,
        "status": overall_status(facts, validation),
        "issues": issues,
        "metrics": metrics,
        "review_queue": review_queue,
        "auditor_hints": hints,
    })
    return ReaderResult.model_validate(updated.model_dump())
