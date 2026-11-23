"""Tools the control loop can invoke.

Every tool is read-only with respect to *reported values*: they add statements,
re-extract with a different deterministic strategy, or improve labels. None of
them rewrites a number that was already read.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..documents.ir import StatementBlock
from ..documents.pdf import DocumentLoadError, parse_pdf
from ..extraction.pdf_extractor import extract_pdf_facts
from ..extraction.statements import build_blocks, infer_blocks_from_content
from ..models import DocumentFormat, FinancialFact, SourceLocation
from ..models import IssueCategory, Severity, ExtractionIssue
from ..mapping import CanonicalMapper
from ..llm.prompts import make_llm_mapper
from .state_types import ToolContext


@dataclass
class ToolResult:
    ok: bool
    observation: str
    update: dict


class AgentTools:
    """Executes one named action against the current run state."""

    def __init__(self, ctx: ToolContext) -> None:
        self.ctx = ctx

    def execute(self, action: str, state: dict) -> ToolResult:
        handler = getattr(self, f"_do_{action}", None)
        if handler is None:
            return ToolResult(False, f"unknown action {action}", {})
        try:
            return handler(state)
        except Exception as exc:  # noqa: BLE001 - a failing tool must not kill the loop
            return ToolResult(False, f"{type(exc).__name__}: {exc}", {})

    # ------------------------------------------------------------------ helpers
    def _covered_pages(self, blocks: list[StatementBlock]) -> set[int]:
        pages: set[int] = set()
        for b in blocks:
            pages.update(range(b.page_start, b.page_end + 1))
        return pages

    @staticmethod
    def _merge_issues(state: dict, new: list[ExtractionIssue]) -> list[ExtractionIssue]:
        issues = list(state.get("issues") or [])
        seen = {(i.code, i.fact_id, i.statement) for i in issues}
        for issue in new:
            key = (issue.code, issue.fact_id, issue.statement)
            if key not in seen:
                issues.append(issue)
                seen.add(key)
        return issues

    # ------------------------------------------------------------------ actions
    def _do_content_classify(self, state: dict) -> ToolResult:
        parsed = state.get("parsed")
        document = state.get("document")
        if parsed is None or document is None or document.format is not DocumentFormat.PDF:
            return ToolResult(False, "content classification is only implemented for PDF", {})
        blocks = list(state.get("blocks") or [])
        new_blocks = infer_blocks_from_content(parsed, self.ctx.mapper, self._covered_pages(blocks))
        if not new_blocks:
            return ToolResult(False, "no untitled page looked like a statement", {})
        facts, issues = extract_pdf_facts(parsed, new_blocks, document.file)
        found = ", ".join(f"{b.statement.value}@p{b.page_start}" for b in new_blocks)
        return ToolResult(
            True,
            f"located {found} by content; +{len(facts)} facts",
            {
                "blocks": blocks + new_blocks,
                "facts": list(state.get("facts") or []) + facts,
                "issues": self._merge_issues(state, issues),
            },
        )

    def _do_alt_parse(self, state: dict) -> ToolResult:
        document = state.get("document")
        parsed = state.get("parsed")
        if document is None or parsed is None or document.format is not DocumentFormat.PDF:
            return ToolResult(False, "alternative parsing is only implemented for PDF", {})
        options = state.get("options")
        try:
            reparsed = parse_pdf(
                state["input_path"],
                document,
                max_pages=getattr(options, "max_pages", None),
                line_tolerance=3.5,
                table_strategy="text",
            )
        except DocumentLoadError as exc:
            return ToolResult(False, f"re-parse failed: {exc}", {})
        blocks = build_blocks(reparsed, prefer_tables=True)
        if not blocks:
            return ToolResult(False, "re-parse found no statements", {})
        facts, issues = extract_pdf_facts(reparsed, blocks, document.file)
        return ToolResult(
            True,
            f"re-parsed with table strategy; {len(blocks)} statements, {len(facts)} facts",
            {
                "parsed": reparsed,
                "blocks": blocks,
                "facts": facts,
                "issues": self._merge_issues(state, issues),
            },
        )

    def _do_relax_mapping(self, state: dict) -> ToolResult:
        facts = list(state.get("facts") or [])
        unmapped = [f for f in facts if f.canonical_name is None]
        if not unmapped:
            return ToolResult(False, "nothing left to map", {})
        relaxed = CanonicalMapper(
            taxonomy=self.ctx.mapper.taxonomy,
            rules=self.ctx.mapper.rules,
            fuzzy_threshold=max(0.55, self.ctx.settings.fuzzy_threshold - 0.12),
            fuzzy_margin=0.03,
            min_confidence=self.ctx.settings.min_mapping_confidence,
        )
        mapped_count = 0
        updated: list[FinancialFact] = []
        for fact in facts:
            if fact.canonical_name is not None:
                updated.append(fact)
                continue
            decision = relaxed.map_label(fact.original_name, fact.statement)
            if decision.canonical_name is None:
                updated.append(fact)
                continue
            mapped_count += 1
            updated.append(
                fact.model_copy(
                    update={
                        "canonical_name": decision.canonical_name,
                        "mapping_method": decision.method,
                        "mapping_confidence": min(decision.confidence, 0.85),
                        "review_required": True,
                        "review_reasons": sorted(set(fact.review_reasons + ["mapping_low_confidence"])),
                    }
                )
            )
        if not mapped_count:
            return ToolResult(False, f"relaxed threshold still left {len(unmapped)} unmapped", {})
        return ToolResult(
            True,
            f"relaxed fuzzy mapping recovered {mapped_count}/{len(unmapped)} labels (flagged for review)",
            {"facts": updated},
        )

    def _do_llm_map(self, state: dict) -> ToolResult:
        if not self.ctx.llm.enabled:
            return ToolResult(False, "LLM disabled", {})
        facts = list(state.get("facts") or [])
        unmapped = [f for f in facts if f.canonical_name is None][:20]
        if not unmapped:
            return ToolResult(False, "nothing left to map", {})
        mapper = CanonicalMapper(
            taxonomy=self.ctx.mapper.taxonomy,
            rules=self.ctx.mapper.rules,
            llm_mapper=make_llm_mapper(self.ctx.llm),
        )
        updates: dict[str, FinancialFact] = {}
        for fact in unmapped:
            decision = mapper.map_label(fact.original_name, fact.statement)
            if decision.canonical_name is None:
                continue
            updates[fact.fact_id] = fact.model_copy(
                update={
                    "canonical_name": decision.canonical_name,
                    "mapping_method": decision.method,
                    "mapping_confidence": decision.confidence,
                    "review_required": True,
                    "review_reasons": sorted(set(fact.review_reasons + ["mapping_low_confidence"])),
                }
            )
        if not updates:
            return ToolResult(False, "the LLM abstained on every candidate", {})
        return ToolResult(
            True,
            f"LLM adjudicated {len(updates)}/{len(unmapped)} labels",
            {"facts": [updates.get(f.fact_id, f) for f in facts]},
        )

    def _do_escalate(self, state: dict) -> ToolResult:
        return ToolResult(
            True,
            "residual deficits need a human; stopping the loop",
            {"route": "manual_review"},
        )


__all__ = ["AgentTools", "ToolResult"]
