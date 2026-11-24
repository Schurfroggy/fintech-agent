"""Assemble ReaderResult from extracted facts (no blocks, no parsers)."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from ..concepts import Taxonomy
from ..models import (
    SCHEMA_VERSION,
    AuditorHints,
    ConsolidationScope,
    DocumentFormat,
    DocumentMeta,
    ExtractionIssue,
    FinancialFact,
    FinancialReport,
    FinancialStatement,
    LLMUsage,
    NodeLog,
    PipelineInfo,
    ReaderConfigSnapshot,
    ReaderMetrics,
    ReaderResult,
    ReportPeriod,
    ReviewItem,
    RunStatus,
    Severity,
    StatementType,
)

if TYPE_CHECKING:
    from ..graph.state import RunOptions

ORDER = (StatementType.BALANCE_SHEET, StatementType.INCOME_STATEMENT, StatementType.CASH_FLOW_STATEMENT)


def stub_document(name: str, error: str) -> DocumentMeta:
    digest = "0" * 64
    return DocumentMeta(
        file=name,
        format=DocumentFormat.FINREPORTING,
        file_size_bytes=0,
        sha256=digest,
        warnings=[f"extraction failed: {error}"],
    )


def periods_from_facts(facts: list[FinancialFact]) -> list[ReportPeriod]:
    seen: dict[tuple, ReportPeriod] = {}
    for fact in facts:
        key = (fact.period_type, fact.period_start, fact.period_end)
        if key not in seen:
            seen[key] = ReportPeriod(
                period_type=fact.period_type,
                period_start=fact.period_start,
                period_end=fact.period_end,
                fiscal_year=fact.fiscal_year,
                label=fact.period_label or fact.period_end.isoformat(),
                is_primary=not fact.is_comparative,
            )
    return sorted(seen.values(), key=lambda p: p.period_end, reverse=True)


def build_result(
    *,
    run_id: str,
    deps,
    options: RunOptions,
    document: DocumentMeta | None,
    facts: list[FinancialFact],
    issues: list[ExtractionIssue],
    coverage: dict[str, float],
    stats: dict[str, int],
    logs: list[NodeLog],
    durations: dict[str, float],
    status: RunStatus,
    error: str | None = None,
    review_items: list[ReviewItem] | None = None,
) -> ReaderResult:
    doc = document or stub_document(options.symbol or "unknown", error or "no document")
    grouped: dict[StatementType, list[FinancialFact]] = {s: [] for s in ORDER}
    for fact in facts:
        grouped.setdefault(fact.statement, []).append(fact)

    statements: list[FinancialStatement] = []
    for statement, group in grouped.items():
        if not group:
            continue
        group.sort(key=lambda f: (f.period_end, f.original_name.lower()), reverse=True)
        statements.append(
            FinancialStatement(
                statement=statement,
                title=f"{statement.value} (FinReporting)",
                scope=group[0].consolidation_scope,
                currency=next((f.currency for f in group if f.currency), None),
                unit_label=None,
                scale=group[0].scale,
                periods=periods_from_facts(group),
                page_numbers=[],
                table_ids=[],
                facts=group,
                is_present=True,
                classification_method="finreporting",
                classification_confidence=0.95,
            )
        )

    periods = periods_from_facts(facts)
    metrics = ReaderMetrics(
        statements_found=len(statements),
        statements_expected=3,
        facts_total=stats.get("facts_total", len(facts)),
        facts_present=stats.get("facts_present", 0),
        facts_missing=stats.get("facts_missing", 0),
        facts_not_applicable=stats.get("facts_not_applicable", 0),
        facts_unmapped=0,
        facts_review_required=0,
        duplicate_facts=0,
        source_conflicts=sum(1 for i in issues if i.code == "VALUE_CONFLICT"),
        issues_error=sum(1 for i in issues if i.severity is Severity.ERROR),
        issues_warning=sum(1 for i in issues if i.severity is Severity.WARNING),
        coverage=coverage,
        total_duration_ms=round(sum(durations.values()) * 1000, 2),
        stage_durations_ms={k: round(v * 1000, 2) for k, v in durations.items()},
    )

    available = [s.statement.value for s in statements]
    return ReaderResult(
        schema_version=SCHEMA_VERSION,  # type: ignore[arg-type]
        run_id=run_id,
        generated_at=datetime.now().astimezone(),
        status=status,
        report=FinancialReport(
            report_id=f"REP-{run_id}",
            document=doc,
            company_name=doc.company_name,
            fiscal_year=doc.fiscal_year,
            periods=periods,
            statements=statements,
            xbrl_taxonomy="us-gaap" if doc.format is DocumentFormat.FINREPORTING else None,
        ),
        issues=issues,
        review_queue=review_items or [],
        metrics=metrics,
        llm_usage=LLMUsage(),
        pipeline=PipelineInfo(nodes=logs, checkpointer="none"),
        config=ReaderConfigSnapshot(use_llm=False, max_retries=0),
        auditor_hints=AuditorHints(
            periods_available=[p.label for p in periods],
            statements_available=available,
            partially_read=len(available) < 3,
            recommended_focus=[i.code for i in issues if i.severity is Severity.ERROR][:10],
        ),
        error=error,
    )


__all__ = ["build_result", "periods_from_facts", "stub_document", "time"]
