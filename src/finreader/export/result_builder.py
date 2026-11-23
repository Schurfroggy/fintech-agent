"""Assemble the public ``ReaderResult`` from the graph state."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..documents.ir import DocumentMeta, StatementBlock
from ..graph.state import GraphDeps, RunOptions
from ..agent.policy import GOAL
from ..models import (
    SCHEMA_VERSION,
    AgentStep,
    AuditorHints,
    DocumentFormat,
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
    ValueStatus,
)

STATEMENT_ORDER = (
    StatementType.BALANCE_SHEET,
    StatementType.INCOME_STATEMENT,
    StatementType.CASH_FLOW_STATEMENT,
)


def stub_document(path: str, error: str) -> DocumentMeta:
    p = Path(path)
    digest = "0" * 64
    size = 0
    if p.exists():
        size = p.stat().st_size
        from ..documents.pdf import sha256_file

        digest = sha256_file(p)
    return DocumentMeta(
        file=p.name,
        format=DocumentFormat.UNKNOWN,
        file_size_bytes=size,
        sha256=digest,
        warnings=[f"document could not be read: {error}"],
    )


def _statement_blocks(blocks: list[StatementBlock]) -> list[StatementBlock]:
    ordered = sorted(
        blocks,
        key=lambda b: (STATEMENT_ORDER.index(b.statement) if b.statement in STATEMENT_ORDER else 99, b.page_start),
    )
    return ordered


def build_financial_statement(block: StatementBlock, facts: list[FinancialFact]) -> FinancialStatement:
    return FinancialStatement(
        statement=block.statement,
        title=block.title,
        scope=block.scope,
        currency=block.currency,
        unit_label=block.unit_label,
        scale=block.scale,
        periods=block.periods,
        page_numbers=sorted({f.source.page for f in facts if f.source.page} | {block.page_start}),
        table_ids=block.table_ids,
        facts=facts,
        is_present=bool(facts),
        classification_method=block.method,
        classification_confidence=block.confidence,
    )


def build_reader_result(
    *,
    run_id: str,
    input_path: str,
    deps: GraphDeps,
    options: RunOptions,
    document: DocumentMeta | None,
    blocks: list[StatementBlock],
    facts: list[FinancialFact],
    issues: list[ExtractionIssue],
    review_items: list[ReviewItem],
    coverage: dict[str, float],
    stats: dict[str, int],
    logs: list[NodeLog],
    durations: dict[str, float],
    llm_usage: LLMUsage,
    agent_trace: list[AgentStep] | None = None,
    status: RunStatus,
    graph_id: str | None = None,
    checkpointer: str = "memory",
    error: str | None = None,
) -> ReaderResult:
    doc = document or stub_document(input_path, error or "unknown loading error")

    grouped: dict[StatementType, list[FinancialFact]] = {s: [] for s in STATEMENT_ORDER}
    for fact in facts:
        grouped.setdefault(fact.statement, []).append(fact)
    for group in grouped.values():
        group.sort(key=lambda f: (f.original_name.lower(),))
        group.sort(key=lambda f: (f.period_end, -int(f.is_comparative)), reverse=True)

    statements: list[FinancialStatement] = []
    for statement, group in grouped.items():
        block = next((b for b in blocks if b.statement == statement), None)
        if block is None:
            if not group:
                continue
            primary = next((f for f in group if not f.is_comparative), group[0])
            block = StatementBlock(
                statement=statement,
                title=f"{statement.value} (reconstructed)",
                page_start=primary.source.page or 0,
                page_end=primary.source.page or 0,
                periods=[
                    ReportPeriod(
                        period_type=primary.period_type,
                        period_start=primary.period_start,
                        period_end=primary.period_end,
                        fiscal_year=primary.fiscal_year,
                        label=primary.period_label or primary.period_end.isoformat(),
                        is_primary=True,
                    )
                ],
                currency=next((f.currency for f in group if f.currency), None),
                scope=group[0].consolidation_scope,
                method="reconstructed",
                confidence=0.5,
            )
        statements.append(build_financial_statement(block, group))

    period_map: dict[tuple, ReportPeriod] = {}
    for st in statements:
        for p in st.periods:
            period_map[(p.period_type, p.period_start, p.period_end)] = p
    periods = sorted(period_map.values(), key=lambda p: p.period_end, reverse=True)

    duration_total = round(sum(durations.values()) * 1000, 2)
    metrics = ReaderMetrics(
        statements_found=sum(1 for s in statements if s.is_present),
        statements_expected=3,
        facts_total=len(facts),
        facts_present=sum(1 for f in facts if f.value_status is ValueStatus.PRESENT),
        facts_missing=sum(1 for f in facts if f.value_status is ValueStatus.MISSING),
        facts_not_applicable=sum(1 for f in facts if f.value_status is ValueStatus.NOT_APPLICABLE),
        facts_unmapped=sum(1 for f in facts if f.canonical_name is None),
        facts_review_required=sum(1 for f in facts if f.review_required),
        duplicate_facts=stats.get("duplicate_facts", 0),
        source_conflicts=stats.get("source_conflicts", 0),
        issues_error=sum(1 for i in issues if i.severity is Severity.ERROR),
        issues_warning=sum(1 for i in issues if i.severity is Severity.WARNING),
        coverage=coverage,
        total_duration_ms=duration_total,
        stage_durations_ms={k: round(v * 1000, 2) for k, v in durations.items()},
    )

    available = [s.statement.value for s in statements if s.is_present]
    hints = AuditorHints(
        periods_available=[p.label for p in periods],
        statements_available=available,
        partially_read=len(available) < 3 or metrics.facts_unmapped > 0,
        recommended_focus=[
            item.reason.value for item in review_items if item.status == "open"
        ][:10],
    )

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
            xbrl_taxonomy=(
                "us-gaap"
                if doc.format in {DocumentFormat.XBRL_INSTANCE, DocumentFormat.IXBRL}
                and any("us-gaap:" in (f.evidence[0].xbrl.concept if f.evidence[0].xbrl else "") for f in facts)
                else None
            ),
        ),
        issues=issues,
        review_queue=review_items,
        metrics=metrics,
        llm_usage=llm_usage,
        pipeline=PipelineInfo(
            graph_id=graph_id,
            checkpointer=checkpointer,
            nodes=logs,
            retries={k: v - 1 for k, v in stats.items() if k.startswith("attempts_") and v > 1},
            agent_trace=list(agent_trace or []),
            goal=GOAL,
        ),
        config=ReaderConfigSnapshot(
            use_llm=deps.settings.llm_enabled(),
            llm_model=deps.settings.llm_model if deps.settings.llm_enabled() else None,
            llm_temperature=deps.settings.llm_temperature if deps.settings.llm_enabled() else None,
            max_retries=options.max_retries,
            fuzzy_threshold=deps.settings.fuzzy_threshold,
            min_mapping_confidence=deps.settings.min_mapping_confidence,
            review_mode=options.review_mode,
        ),
        auditor_hints=hints,
        error=error,
    )


__all__ = ["build_financial_statement", "build_reader_result", "stub_document"]
