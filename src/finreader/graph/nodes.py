"""LangGraph nodes. Each node is a pure-ish function ``ReaderState -> NodeUpdate``.

Node contracts (inputs -> outputs) are documented on each method and enforced by
``finreader.models``; the graph wiring itself lives in ``builder.py``.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from ..documents.ir import ParsedDocument, ReportPeriod, StatementBlock
from ..documents.pdf import DocumentLoadError, load_meta, parse_pdf
from ..documents.xbrl import XbrlParseError, detect_format, parse_xbrl
from ..documents.ocr import get_ocr_provider
from ..export.result_builder import build_reader_result, stub_document
from ..extraction.pdf_extractor import extract_pdf_facts
from ..extraction.statements import build_blocks
from ..extraction.xbrl_extractor import build_xbrl_blocks, extract_xbrl_facts
from ..llm.prompts import make_llm_mapper
from ..mapping import CanonicalMapper
from ..agent.policy import GOAL, assess, choose_action
from ..agent.state_types import ToolContext
from ..agent.tools import AgentTools
from ..models import (
    AgentStep,
    ConsolidationScope,
    DocumentFormat,
    MappingMethod,
    ExtractionIssue,
    FinancialFact,
    IssueCategory,
    IssueStatus,
    LLMUsage,
    NodeLog,
    ResolutionAction,
    ReviewItem,
    RunStatus,
    Severity,
    Stage,
    StatementType,
)
from ..validation.checks import overall_status, validate_extraction
from .state import GraphDeps, NodeUpdate, ReaderState, RunOptions

_MAX_ISSUES = 500


class ReaderNodes:
    def __init__(self, deps: GraphDeps) -> None:
        self.deps = deps
        mapper = self.deps.mapper
        if self.deps.llm.enabled and mapper.llm_mapper is None:
            mapper = CanonicalMapper(
                taxonomy=deps.taxonomy,
                rules=mapper.rules,
                fuzzy_threshold=deps.settings.fuzzy_threshold,
                min_confidence=deps.settings.min_mapping_confidence,
                llm_mapper=make_llm_mapper(deps.llm),
            )
        self.mapper = mapper

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _issues(state: ReaderState) -> list[ExtractionIssue]:
        return list(state.get("issues") or [])

    @staticmethod
    def _add_issue(state: ReaderState, issues: list[ExtractionIssue], **kwargs) -> ExtractionIssue:
        issue = ExtractionIssue(issue_id=f"I{len(issues) + 1:04d}", **kwargs)
        if len(issues) < _MAX_ISSUES:
            issues.append(issue)
        return issue

    def _attempt(self, state: ReaderState, stage: str) -> tuple[int, dict[str, int]]:
        attempts = dict(state.get("attempts") or {})
        n = attempts.get(stage, 0)
        attempts[stage] = n + 1
        return n, attempts

    # ----------------------------------------------------------------- Node 1
    def load_document(self, state: ReaderState) -> NodeUpdate:
        """Input: ``input_path``. Output: ``document`` (+ ``parsed`` for XBRL)."""
        path = Path(state["input_path"])
        issues = self._issues(state)
        if not path.exists():
            self._add_issue(
                state,
                issues,
                stage="load",
                severity=Severity.ERROR,
                category=IssueCategory.UNSUPPORTED_DOCUMENT,
                code="FILE_NOT_FOUND",
                message=f"file not found: {path}",
                resolution_action=ResolutionAction.ABORT,
            )
            return {
                "issues": issues,
                "document": stub_document(str(path), "file not found"),
                "stage": Stage.FAILED.value,
                "status": RunStatus.FAILED,
                "error": f"file not found: {path}",
                "route": ResolutionAction.ABORT.value,
            }

        suffix = path.suffix.lower()
        if suffix in {".xml", ".xbrl", ".htm", ".html"}:
            if detect_format(path) is DocumentFormat.UNKNOWN:
                self._add_issue(
                    state,
                    issues,
                    stage="load",
                    severity=Severity.ERROR,
                    category=IssueCategory.UNSUPPORTED_DOCUMENT,
                    code="NOT_XBRL",
                    message=f"{path.name}: looks like HTML/XML but contains no XBRL facts",
                    resolution_action=ResolutionAction.ABORT,
                )
                return {
                    "issues": issues,
                    "document": stub_document(str(path), "not XBRL"),
                    "stage": Stage.FAILED.value,
                    "status": RunStatus.FAILED,
                    "error": "no XBRL facts found",
                    "route": ResolutionAction.ABORT.value,
                }
            parsed = parse_xbrl(path)
            return {"document": parsed.meta, "parsed": parsed, "stage": Stage.LOAD.value}

        if suffix != ".pdf":
            self._add_issue(
                state,
                issues,
                stage="load",
                severity=Severity.ERROR,
                category=IssueCategory.UNSUPPORTED_DOCUMENT,
                code="UNSUPPORTED_EXTENSION",
                message=f"unsupported file type: {suffix or '(none)'}",
                resolution_action=ResolutionAction.ABORT,
            )
            return {
                "issues": issues,
                "document": stub_document(str(path), "unsupported"),
                "stage": Stage.FAILED.value,
                "status": RunStatus.FAILED,
                "error": f"unsupported file type {suffix}",
                "route": ResolutionAction.ABORT.value,
            }

        meta = load_meta(path)
        if meta.is_encrypted:
            self._add_issue(
                state,
                issues,
                stage="load",
                severity=Severity.ERROR,
                category=IssueCategory.ENCRYPTED_DOCUMENT,
                code="PDF_ENCRYPTED",
                message="PDF is encrypted; decrypt it before running the Reader",
                resolution_action=ResolutionAction.ABORT,
            )
            return {
                "issues": issues,
                "document": meta,
                "stage": Stage.FAILED.value,
                "status": RunStatus.FAILED,
                "error": "encrypted PDF",
                "route": ResolutionAction.ABORT.value,
            }
        return {"document": meta, "parsed": None, "stage": Stage.LOAD.value}

    # ------------------------------------------------ FinReporting entry point
    def load_finreporting(self, state: ReaderState) -> NodeUpdate:
        """Engine=finreporting: extract with the vendored US module, then rejoin the graph."""
        from ..adapters.finreporting import FinReportingError, resolve_cik, run_us_extraction, to_facts

        options = state.get("options") or RunOptions()
        issues = self._issues(state)
        symbol = (options.symbol or "").upper()
        if not symbol:
            self._add_issue(
                state,
                issues,
                stage="load",
                severity=Severity.ERROR,
                category=IssueCategory.UNSUPPORTED_DOCUMENT,
                code="FINREPORTING_NO_SYMBOL",
                message="engine=finreporting requires a ticker symbol",
                resolution_action=ResolutionAction.ABORT,
            )
            return {
                "issues": issues,
                "stage": Stage.FAILED.value,
                "status": RunStatus.FAILED,
                "error": "missing symbol",
                "route": "abort",
            }
        try:
            cik = options.cik or resolve_cik(symbol)
            xlsx = run_us_extraction(symbol, cik, Path("out/finreporting"))
            facts, fr_issues, document = to_facts(xlsx, source_name=f"{symbol} 10-K (FinReporting)")
        except FinReportingError as exc:
            self._add_issue(
                state,
                issues,
                stage="load",
                severity=Severity.ERROR,
                category=IssueCategory.PARSE_ERROR,
                code="FINREPORTING_FAILED",
                message=str(exc)[:500],
                resolution_action=ResolutionAction.ABORT,
            )
            return {
                "issues": issues,
                "stage": Stage.FAILED.value,
                "status": RunStatus.FAILED,
                "error": str(exc)[:500],
                "route": "abort",
            }
        issues.extend(fr_issues)
        # Validator works on blocks; rebuild them from the facts so statement
        # presence/coverage checks behave the same as for the native engines.
        blocks: list[StatementBlock] = []
        for statement in (
            StatementType.BALANCE_SHEET,
            StatementType.INCOME_STATEMENT,
            StatementType.CASH_FLOW_STATEMENT,
        ):
            group = [f for f in facts if f.statement is statement]
            if not group:
                continue
            periods = []
            for f in group:
                if not any(p.period_end == f.period_end and p.period_type == f.period_type for p in periods):
                    periods.append(
                        ReportPeriod(
                            period_type=f.period_type,
                            period_start=f.period_start,
                            period_end=f.period_end,
                            fiscal_year=f.fiscal_year,
                            label=f.period_label or f.period_end.isoformat(),
                            is_primary=not f.is_comparative,
                        )
                    )
            periods.sort(key=lambda p: p.period_end, reverse=True)
            blocks.append(
                StatementBlock(
                    statement=statement,
                    title=f"{statement.value} (FinReporting)",
                    page_start=0,
                    page_end=0,
                    periods=periods,
                    currency=next((f.currency for f in group if f.currency), None),
                    scale=1,
                    scope=ConsolidationScope.CONSOLIDATED,
                    confidence=0.95,
                    method="finreporting:adapter",
                )
            )
        return {
            "document": document,
            "parsed": None,
            "blocks": blocks,
            "facts": facts,
            "issues": issues,
            "stage": Stage.LOAD.value,
        }

    # ----------------------------------------------------------------- Node 2
    def parse_document(self, state: ReaderState) -> NodeUpdate:
        """Input: ``document``. Output: ``parsed`` (pages, tables, text lines)."""
        document = state.get("document")
        if document is None:
            return {"stage": Stage.FAILED.value, "status": RunStatus.FAILED, "error": "no document"}
        if document.format in {DocumentFormat.XBRL_INSTANCE, DocumentFormat.IXBRL}:
            return {"parsed": state.get("parsed"), "stage": Stage.PARSE.value}

        attempt, attempts = self._attempt(state, "parse")
        issues = self._issues(state)
        options = state.get("options") or RunOptions()
        try:
            parsed = parse_pdf(
                state["input_path"],
                document,
                max_pages=options.max_pages,
                line_tolerance=2.5 if attempt == 0 else 3.5,
                table_strategy="lines" if attempt == 0 else "text",
            )
        except DocumentLoadError as exc:
            self._add_issue(
                state,
                issues,
                stage="parse",
                severity=Severity.ERROR,
                category=IssueCategory.PARSE_ERROR,
                code="PDF_PARSE_FAILED",
                message=str(exc),
                resolution_action=ResolutionAction.ABORT,
                attempt=attempt,
            )
            return {
                "issues": issues,
                "attempts": attempts,
                "stage": Stage.FAILED.value,
                "status": RunStatus.FAILED,
                "error": str(exc),
                "route": ResolutionAction.ABORT.value,
            }
        except Exception as exc:  # noqa: BLE001 - parser crashes must not kill the run
            self._add_issue(
                state,
                issues,
                stage="parse",
                severity=Severity.ERROR,
                category=IssueCategory.PARSE_ERROR,
                code="PDF_PARSER_CRASH",
                message=f"{type(exc).__name__}: {exc}",
                resolution_action=ResolutionAction.RETRY_PARSE if attempt < 1 else ResolutionAction.MANUAL_REVIEW,
                attempt=attempt,
            )
            return {"issues": issues, "attempts": attempts, "stage": Stage.PARSE.value}

        parsed_doc: ParsedDocument = parsed
        if parsed_doc.pages and all(p.is_scanned for p in parsed_doc.pages[:3]):
            provider = get_ocr_provider(self.deps.settings)
            if provider is None:
                self._add_issue(
                    state,
                    issues,
                    stage="parse",
                    severity=Severity.ERROR,
                    category=IssueCategory.OCR_REQUIRED,
                    code="SCANNED_PDF_NO_OCR",
                    message=(
                        "PDF has no usable text layer and no OCR provider is configured "
                        "(set FINREADER_OCR_PROVIDER=tesseract after installing pytesseract)"
                    ),
                    resolution_action=ResolutionAction.MANUAL_REVIEW,
                    attempt=attempt,
                )
        return {"parsed": parsed_doc, "attempts": attempts, "issues": issues, "stage": Stage.PARSE.value}

    # ----------------------------------------------------------------- Node 3
    def classify_statements(self, state: ReaderState) -> NodeUpdate:
        """Input: ``parsed``. Output: ``blocks`` (one per located statement)."""
        parsed = state.get("parsed")
        document = state.get("document")
        issues = self._issues(state)
        if parsed is None or document is None:
            return {"stage": Stage.FAILED.value, "status": RunStatus.FAILED, "error": "nothing parsed"}

        if document.format in {DocumentFormat.XBRL_INSTANCE, DocumentFormat.IXBRL}:
            blocks = build_xbrl_blocks(parsed, self.mapper)
        else:
            attempt = (state.get("attempts") or {}).get("parse", 0)
            blocks = build_blocks(parsed, prefer_tables=attempt > 0)

        if not blocks:
            self._add_issue(
                state,
                issues,
                stage="classify",
                severity=Severity.ERROR,
                category=IssueCategory.TABLE_NOT_FOUND,
                code="NO_STATEMENTS_FOUND",
                message="no statement headings were recognised in the document",
                resolution_action=ResolutionAction.RETRY_PARSE,
            )
            return {"blocks": [], "issues": issues, "stage": Stage.CLASSIFY.value}

        found = {b.statement for b in blocks}
        for statement in (
            StatementType.BALANCE_SHEET,
            StatementType.INCOME_STATEMENT,
            StatementType.CASH_FLOW_STATEMENT,
        ):
            if statement not in found:
                self._add_issue(
                    state,
                    issues,
                    stage="classify",
                    severity=Severity.WARNING,
                    category=IssueCategory.STATEMENT_MISSING,
                    code="STATEMENT_NOT_CLASSIFIED",
                    message=f"{statement.value} heading not recognised",
                    statement=statement,
                )
        return {"blocks": blocks, "issues": issues, "stage": Stage.CLASSIFY.value}

    # ----------------------------------------------------------------- Node 4
    def extract_facts(self, state: ReaderState) -> NodeUpdate:
        """Input: ``parsed`` + ``blocks``. Output: ``facts`` (canonical_name=null)."""
        parsed = state.get("parsed")
        document = state.get("document")
        blocks = list(state.get("blocks") or [])
        issues = self._issues(state)
        if parsed is None or document is None:
            return {"stage": Stage.FAILED.value, "status": RunStatus.FAILED, "error": "nothing parsed"}

        if document.format in {DocumentFormat.XBRL_INSTANCE, DocumentFormat.IXBRL}:
            facts, new_issues = extract_xbrl_facts(parsed, self.mapper)
        else:
            facts, new_issues = extract_pdf_facts(parsed, blocks, document.file)

        issues.extend(new_issues)
        facts = self._dedupe_identical(facts, issues)
        if not facts:
            self._add_issue(
                state,
                issues,
                stage="extract",
                severity=Severity.ERROR,
                category=IssueCategory.EXTRACTION_ERROR,
                code="NO_FACTS_EXTRACTED",
                message="statements were located but no line items could be read",
                resolution_action=ResolutionAction.RETRY_EXTRACT,
            )
        return {"facts": facts, "issues": issues, "stage": Stage.EXTRACT.value}

    def _dedupe_identical(self, facts: list[FinancialFact], issues: list[ExtractionIssue]) -> list[FinancialFact]:
        """Drop byte-identical duplicates (same page/row/value); keep conflicts."""
        seen: dict[tuple, FinancialFact] = {}
        out: list[FinancialFact] = []
        for fact in facts:
            key = (
                fact.statement,
                fact.original_name.lower(),
                fact.period_end,
                str(fact.value),
                fact.source.page,
                fact.source.row_index,
            )
            if key in seen:
                continue
            seen[key] = fact
            out.append(fact)
        return out

    # ----------------------------------------------------------------- Node 5
    def _map_list(self, facts: list[FinancialFact]) -> tuple[list[FinancialFact], int]:
        """Canonical mapping for a list of (still unmapped) facts."""
        mapped: list[FinancialFact] = []
        unmapped = 0
        for fact in facts:
            if fact.evidence and fact.evidence[0].xbrl is not None:
                decision = self.mapper.map_xbrl(fact.evidence[0].xbrl.concept, fact.statement)
            else:
                decision = self.mapper.map_label(fact.original_name, fact.statement)

            if decision.canonical_name is None:
                unmapped += 1
                mapped.append(
                    fact.model_copy(
                        update={
                            "canonical_name": None,
                            "mapping_method": decision.method,
                            "mapping_confidence": 0.0,
                            "review_required": True,
                            "review_reasons": sorted(set(fact.review_reasons + ["unmapped"])),
                            "notes": (fact.notes + "; " if fact.notes else "") + decision.rationale,
                        }
                    )
                )
                continue

            review = fact.review_required or decision.confidence < self.deps.settings.min_mapping_confidence
            reasons = list(fact.review_reasons)
            if decision.confidence < self.deps.settings.min_mapping_confidence:
                reasons.append("mapping_low_confidence")
            mapped.append(
                fact.model_copy(
                    update={
                        "canonical_name": decision.canonical_name,
                        "mapping_method": decision.method,
                        "mapping_confidence": decision.confidence,
                        "review_required": review,
                        "review_reasons": sorted(set(reasons)),
                        "notes": (fact.notes + "; " if fact.notes else "") + decision.rationale,
                    }
                )
            )
        return mapped, unmapped

    def map_concepts(self, state: ReaderState) -> NodeUpdate:
        """Input: ``facts``. Output: facts with ``canonical_name`` / mapping provenance."""
        facts = list(state.get("facts") or [])
        mapped, unmapped = self._map_list(facts)
        usage = getattr(self.deps.llm, "usage", None) or LLMUsage()
        return {
            "facts": mapped,
            "stage": Stage.MAP.value,
            "stats": {**(state.get("stats") or {}), "unmapped": unmapped},
            "llm_usage": usage,
        }

    # ----------------------------------------------------------------- Node 6
    def validate_extraction(self, state: ReaderState) -> NodeUpdate:
        """Input: facts + blocks. Output: issues, review items, coverage, route."""
        facts = list(state.get("facts") or [])
        blocks = list(state.get("blocks") or [])
        document = state.get("document")
        options = state.get("options") or RunOptions()
        issues = self._issues(state)
        if document is None:
            return {"stage": Stage.FAILED.value, "status": RunStatus.FAILED, "error": "no document"}

        attempt, attempts = self._attempt(state, "validate")
        outcome = validate_extraction(
            facts,
            blocks,
            document,
            self.mapper,
            min_mapping_confidence=self.deps.settings.min_mapping_confidence,
            min_coverage=self.deps.settings.min_coverage,
            attempt=attempt,
        )

        # Drop previously recorded validation issues (idempotent re-validation)
        # and close issues whose condition no longer holds after an agent action.
        kept = [i for i in issues if i.stage != "validate"]
        present = {b.statement for b in blocks}
        refreshed: list[ExtractionIssue] = []
        for issue in kept:
            if (
                issue.code in {"STATEMENT_NOT_FOUND", "STATEMENT_NOT_CLASSIFIED"}
                and issue.statement in present
                and issue.status is not IssueStatus.RESOLVED
            ):
                refreshed.append(
                    issue.model_copy(
                        update={"status": IssueStatus.RESOLVED, "details": {**issue.details, "resolved_by": "agent"}}
                    )
                )
            else:
                refreshed.append(issue)
        kept = refreshed
        merged = kept + outcome.issues
        review = list(state.get("review_items") or [])
        # A review item about a missing statement is obsolete once we found it.
        review = [
            r.model_copy(update={"status": "resolved", "resolution": "located by agent"})
            if (r.reason.value == "missing_statement" and r.statement in present and r.status == "open")
            else r
            for r in review
        ]
        existing_keys = {(r.reason, r.fact_id, r.statement) for r in review}
        for item in outcome.review_items:
            if (item.reason, item.fact_id, item.statement) not in existing_keys:
                review.append(item)

        route = outcome.route
        if options.max_retries == 0 and route in {
            ResolutionAction.RETRY_PARSE,
            ResolutionAction.RETRY_EXTRACT,
        }:
            route = ResolutionAction.MANUAL_REVIEW if outcome.review_items else ResolutionAction.NONE

        stats = dict(state.get("stats") or {})
        stats.update(outcome.stats)
        stats[f"attempts_validate"] = attempts["validate"]
        return {
            "issues": merged,
            "review_items": review,
            "coverage": outcome.coverage,
            "stats": stats,
            "attempts": attempts,
            "route": route.value,
            "stage": Stage.VALIDATE.value,
        }

    # ------------------------------------------------------- control loop node
    def agent_step(self, state: ReaderState) -> NodeUpdate:
        """One decision of the autonomous loop.

        Assess the goal -> pick the most useful tool -> run it -> record the
        observation. Returns ``route="again"`` to re-validate, or a terminal
        route (export / human review) when the goal is met, the budget is spent,
        or nothing better is left to try.
        """
        trace = list(state.get("agent_trace") or [])
        blocks = list(state.get("blocks") or [])
        facts = list(state.get("facts") or [])
        issues = self._issues(state)
        options = state.get("options") or RunOptions()

        if not self.deps.settings.agent_enabled:
            return {"agent_trace": trace, "route": _legacy_route(state), "stage": Stage.VALIDATE.value}

        report = assess(
            blocks,
            facts,
            issues,
            [s.action for s in trace],
            min_coverage=self.deps.settings.min_coverage,
        )
        if report.met:
            return {"agent_trace": trace, "route": "export", "stage": Stage.REVIEW.value}

        if len(trace) >= self.deps.settings.max_agent_steps:
            route = "manual_review" if state.get("review_items") else "export"
            return {"agent_trace": trace, "route": route, "stage": Stage.REVIEW.value}

        if self.deps.settings.agent_mode == "llm" and self.deps.llm.enabled:
            from ..agent.llm_loop import run_llm_loop

            remaining = max(1, self.deps.settings.max_agent_steps - len(trace))
            updates, llm_trace, route = run_llm_loop(
                ToolContext(self.deps.settings, self.mapper, self.deps.llm),
                dict(state),
                budget=remaining,
                deficits_summary=report.summary,
            )
            for offset, item in enumerate(llm_trace, start=len(trace) + 1):
                item.step = offset
            updates["agent_trace"] = trace + llm_trace
            updates["route"] = route
            updates["stage"] = Stage.REVIEW.value
            return updates  # type: ignore[return-value]

        action = choose_action(report, {s.action for s in trace}, llm_enabled=self.deps.llm.enabled)
        if action is None:
            route = "manual_review" if state.get("review_items") else "export"
            return {"agent_trace": trace, "route": route, "stage": Stage.REVIEW.value}

        tools = AgentTools(ToolContext(self.deps.settings, self.mapper, self.deps.llm))
        started = datetime.now().astimezone()
        t0 = time.perf_counter()
        result = tools.execute(action, state)
        duration = round((time.perf_counter() - t0) * 1000, 2)

        step = AgentStep(
            step=len(trace) + 1,
            action=action,
            rationale=report.summary,
            observation=result.observation,
            ok=result.ok,
            started_at=started,
            duration_ms=duration,
        )
        update: NodeUpdate = dict(result.update)  # type: ignore[assignment]
        if result.ok and "facts" in update:
            facts_out = list(update["facts"])
            pending = [f for f in facts_out if f.canonical_name is None]
            if pending:
                remapped, _ = self._map_list(pending)
                by_id = {f.fact_id: f for f in remapped}
                update["facts"] = [by_id.get(f.fact_id, f) for f in facts_out]
        update["agent_trace"] = trace + [step]
        update["route"] = update.get("route") or "again"
        update["stage"] = Stage.REVIEW.value
        return update

    # --------------------------------------------------------------- HITL node
    def human_review(self, state: ReaderState) -> NodeUpdate:
        """Pause with ``interrupt()`` in interactive mode; otherwise pass through."""
        options = state.get("options") or RunOptions()
        review = list(state.get("review_items") or [])
        pending = [r for r in review if r.status == "open"]

        if options.review_mode == "interactive" and pending:
            from langgraph.types import interrupt

            decisions = interrupt(
                {
                    "run_id": state.get("run_id"),
                    "message": f"{len(pending)} item(s) need human review",
                    "items": [r.model_dump(mode="json") for r in pending],
                }
            )
            review, updated_facts = self._apply_decisions(review, decisions or {}, state)
            return {
                "review_items": review,
                "facts": updated_facts or state.get("facts") or [],
                "stage": Stage.REVIEW.value,
            }

        return {"review_items": review, "stage": Stage.REVIEW.value}

    def _apply_decisions(
        self, review: list[ReviewItem], decisions: dict, state: ReaderState
    ) -> tuple[list[ReviewItem], list[FinancialFact]]:
        from datetime import datetime

        by_id = {r.review_id: r for r in review}
        facts = {f.fact_id: f for f in (state.get("facts") or [])}
        payload = decisions.get("items", decisions) if isinstance(decisions, dict) else {}
        updated: list[ReviewItem] = []
        for rid, item in by_id.items():
            decision = payload.get(rid) if isinstance(payload, dict) else None
            if not decision:
                updated.append(item)
                continue
            status = decision.get("status", "resolved")
            resolution = decision.get("resolution")
            updated.append(
                item.model_copy(
                    update={
                        "status": status,
                        "resolution": resolution,
                        "resolved_by": "human",
                        "resolved_at": datetime.now().astimezone(),
                    }
                )
            )
            if status == "resolved" and item.reason.value == "unmapped_concept" and resolution:
                fact = facts.get(item.fact_id or "")
                if fact is not None:
                    concept = self.deps.taxonomy.get(str(resolution).strip())
                    if concept is not None and concept.statement == fact.statement:
                        facts[fact.fact_id] = fact.model_copy(
                            update={
                                "canonical_name": concept.name,
                                "mapping_method": MappingMethod.MANUAL,
                                "mapping_confidence": 1.0,
                                "review_required": False,
                            }
                        )
        return updated, list(facts.values())

    # ----------------------------------------------------------------- Node 7
    def export_result(self, state: ReaderState) -> NodeUpdate:
        """Input: everything. Output: ``result`` (validated ReaderResult) + JSON file."""
        document = state.get("document")
        options = state.get("options") or RunOptions()
        blocks = list(state.get("blocks") or [])
        facts = list(state.get("facts") or [])
        review = list(state.get("review_items") or [])
        issues = self._issues(state)
        error = state.get("error")

        status = overall_status(
            blocks,
            facts,
            _OutcomeShim(issues, review),
            review_pending=False,
            failed=bool(state.get("status") == RunStatus.FAILED or error),
        )
        if options.strict and status is RunStatus.SUCCESS and any(
            i.severity is Severity.WARNING for i in issues
        ):
            status = RunStatus.PARTIAL

        result = build_reader_result(
            run_id=state.get("run_id", "unknown"),
            input_path=state["input_path"],
            deps=self.deps,
            options=options,
            document=document,
            blocks=blocks,
            facts=facts,
            issues=issues,
            review_items=review,
            coverage=dict(state.get("coverage") or {}),
            stats=dict(state.get("stats") or {}),
            logs=list(state.get("logs") or []),
            durations=dict(state.get("durations") or {}),
            llm_usage=state.get("llm_usage") or LLMUsage(),
            agent_trace=list(state.get("agent_trace") or []),
            status=status,
            checkpointer=state.get("checkpointer", "memory") if isinstance(state, dict) else "memory",
            error=error,
        )

        if options.output_path:
            from ..export.json_export import write_result

            write_result(result, options.output_path)

        return {"result": result, "status": status, "stage": Stage.DONE.value}

    # ----------------------------------------------------------------- failure
    def fail_run(self, state: ReaderState) -> NodeUpdate:
        issues = self._issues(state)
        error = state.get("error") or "run aborted"
        return {
            "issues": issues,
            "status": RunStatus.FAILED,
            "stage": Stage.FAILED.value,
            "error": error,
            "route": ResolutionAction.ABORT.value,
        }


def _legacy_route(state: ReaderState) -> str:
    """Pipeline-only behaviour (agent disabled): honour the validator's retry route."""
    return {
        "retry_parse": "retry_parse",
        "retry_extract": "retry_extract",
        "manual_review": "manual_review",
        "abort": "abort",
    }.get(str(state.get("route") or "none"), "export")


class _OutcomeShim:
    """Adapter so ``overall_status`` can be reused without re-validating."""

    def __init__(self, issues: list[ExtractionIssue], review: list[ReviewItem]) -> None:
        self.issues = issues
        self.review_items = review

    @property
    def errors(self) -> list[ExtractionIssue]:
        return [i for i in self.issues if i.severity is Severity.ERROR]


__all__ = ["ReaderNodes"]
