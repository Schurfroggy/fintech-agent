"""XBRL facts -> StatementBlock list and FinancialFact list."""

from __future__ import annotations

import hashlib
from typing import Iterable

from ..documents.ir import ParsedDocument, RawXbrlFact, ReportPeriod, StatementBlock
from ..documents.xbrl import classify_xbrl_concept
from ..mapping import CanonicalMapper
from ..models import (
    ConsolidationScope,
    PeriodType,
    Evidence,
    ExtractionIssue,
    ExtractionMethod,
    FinancialFact,
    IssueCategory,
    ResolutionAction,
    Severity,
    SourceLocation,
    StatementType,
    ValueStatus,
    XbrlFactDetail,
)

_SKIP_PREFIXES = ("dei:", "xbrldi:", "link:", "xlink:", "country:")


def _fact_id(concept: str, context: str, unit: str | None) -> str:
    raw = f"{concept}|{context}|{unit}"
    return "X" + hashlib.sha1(raw.encode()).hexdigest()[:12]


def _is_annual(raw: RawXbrlFact) -> bool:
    """Annual-report facts: instants, or durations of roughly a year."""
    if raw.period_type is PeriodType.INSTANT:
        return True
    if raw.period_start is None or raw.period_end is None:
        return False
    days = (raw.period_end - raw.period_start).days
    return 350 <= days <= 380


def _skip(raw: RawXbrlFact) -> bool:
    if any(raw.concept.lower().startswith(p) for p in _SKIP_PREFIXES):
        return True
    # Dimensioned facts belong to breakdowns, not to the primary statements.
    if raw.dimensions:
        return True
    # Quarterly / MD&A durations would otherwise collide with annual ones.
    if not _is_annual(raw):
        return True
    return raw.value is None and raw.status is ValueStatus.MISSING


def _statement_of(raw: RawXbrlFact, mapper: CanonicalMapper) -> tuple[StatementType | None, float, str]:
    decision = mapper.map_xbrl(raw.concept, StatementType.UNKNOWN)
    if decision.is_mapped and decision.concept is not None:
        return decision.concept.statement, 1.0, "taxonomy"
    statement, confidence, reason = classify_xbrl_concept(raw.concept, raw.period_type)
    if statement is StatementType.UNKNOWN:
        return None, 0.0, reason
    return statement, confidence, f"heuristic: {reason}"


def _unit_info(fact: RawXbrlFact, parsed: ParsedDocument) -> tuple[str, str | None]:
    measure = (parsed.xbrl_units.get(fact.unit_ref or "") or "").strip()
    if not measure:
        return "currency", None
    low = measure.lower()
    if "/" in measure:
        return "per_share", None
    prefix = low.split(":")[0]
    if prefix == "iso4217":
        return "currency", measure.split(":")[-1].upper()
    if "share" in low:
        return "shares", None
    if low.endswith("pure") or low == "pure":
        return "pure", None
    return "pure", None


def build_xbrl_blocks(parsed: ParsedDocument, mapper: CanonicalMapper) -> list[StatementBlock]:
    """Group facts into the three statements so Node 3 has a uniform output."""
    periods: dict[StatementType, dict[tuple, ReportPeriod]] = {}
    counts: dict[StatementType, int] = {}
    currencies: dict[StatementType, str | None] = {}

    for raw in parsed.xbrl_facts:
        if _skip(raw):
            continue
        statement, _conf, _reason = _statement_of(raw, mapper)
        if statement is None or raw.period_end is None:
            continue
        counts[statement] = counts.get(statement, 0) + 1
        bucket = periods.setdefault(statement, {})
        key = (raw.period_type, raw.period_start, raw.period_end)
        if key not in bucket:
            bucket[key] = ReportPeriod(
                period_type=raw.period_type,
                period_start=raw.period_start,
                period_end=raw.period_end,
                fiscal_year=raw.period_end.year,
                label=f"FY{raw.period_end.year}" if raw.period_start else raw.period_end.isoformat(),
            )
        _unit, currency = _unit_info(raw, parsed)
        if currency and currencies.get(statement) is None:
            currencies[statement] = currency

    blocks: list[StatementBlock] = []
    for statement, bucket in periods.items():
        ordered = sorted(bucket.values(), key=lambda p: p.period_end, reverse=True)
        if ordered:
            ordered[0] = ordered[0].model_copy(update={"is_primary": True})
        blocks.append(
            StatementBlock(
                statement=statement,
                title=f"XBRL {statement.value}",
                page_start=0,
                page_end=0,
                periods=ordered,
                currency=currencies.get(statement),
                scale=1,
                scope=ConsolidationScope.CONSOLIDATED,
                confidence=0.95 if counts.get(statement, 0) > 5 else 0.7,
                method="xbrl:concept-classification",
                notes=["consolidation scope assumed consolidated (dimension-less facts)"],
            )
        )
    blocks.sort(key=lambda b: b.statement.value)
    return blocks


def extract_xbrl_facts(
    parsed: ParsedDocument,
    mapper: CanonicalMapper,
) -> tuple[list[FinancialFact], list[ExtractionIssue]]:
    facts: list[FinancialFact] = []
    issues: list[ExtractionIssue] = []

    for raw in parsed.xbrl_facts:
        if _skip(raw):
            continue
        if raw.period_end is None:
            issues.append(
                ExtractionIssue(
                    issue_id=f"I{len(issues) + 1:04d}",
                    stage="extract",
                    severity=Severity.WARNING,
                    category=IssueCategory.XBRL_CONTEXT_ERROR,
                    code="CONTEXT_WITHOUT_PERIOD",
                    message=f"{raw.concept}: context {raw.context_ref} has no usable period",
                    resolution_action=ResolutionAction.NONE,
                )
            )
            continue

        statement, statement_confidence, reason = _statement_of(raw, mapper)
        if statement is None:
            continue

        unit_type, currency = _unit_info(raw, parsed)
        evidence = Evidence(
            evidence_id="E" + hashlib.sha1(f"{raw.concept}|{raw.context_ref}".encode()).hexdigest()[:10],
            location=SourceLocation(file=parsed.meta.file, page=raw.page),
            original_text=f"{raw.concept} = {raw.value_text} (contextRef={raw.context_ref})",
            parser="xbrl.lxml.inline" if raw.is_inline else "xbrl.lxml.instance",
            extraction_method=ExtractionMethod.IXBRL_FACT if raw.is_inline else ExtractionMethod.XBRL_FACT,
            xbrl=XbrlFactDetail(
                concept=raw.concept,
                namespace_uri=raw.namespace,
                context_ref=raw.context_ref,
                unit_ref=raw.unit_ref,
                decimals=raw.decimals,
                value_text=raw.value_text,
                entity_identifier=raw.entity,
                period_start=raw.period_start,
                period_end=raw.period_end,
                dimensions=raw.dimensions,
                is_inline=raw.is_inline,
                source_document=parsed.meta.file,
            ),
        )

        facts.append(
            FinancialFact(
                fact_id=_fact_id(raw.concept, raw.context_ref, raw.unit_ref),
                statement=statement,
                canonical_name=None,
                original_name=raw.concept.split(":")[-1],
                value=raw.value,
                raw_value=raw.value,
                raw_value_text=raw.value_text,
                value_status=raw.status,
                currency=currency,
                unit=unit_type,
                scale=1,
                period_type=raw.period_type,
                period_start=raw.period_start,
                period_end=raw.period_end,
                fiscal_year=raw.period_end.year,
                period_label=f"FY{raw.period_end.year}" if raw.period_start else raw.period_end.isoformat(),
                is_comparative=False,
                consolidation_scope=ConsolidationScope.CONSOLIDATED,
                source=evidence.location,
                evidence=[evidence],
                extraction_method=evidence.extraction_method,
                confidence=round(0.99 * statement_confidence, 3),
                notes=reason if statement_confidence < 1.0 else None,
            )
        )

    facts.sort(key=lambda f: (f.statement.value, f.period_end, f.original_name.lower()), reverse=True)
    return facts, issues


__all__ = ["build_xbrl_blocks", "extract_xbrl_facts"]
