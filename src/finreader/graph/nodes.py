"""LangGraph nodes: load (FinReporting) -> validate -> export."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..adapters import finreporting
from ..export.result_builder import build_result
from ..filing_source import PdfSource
from ..models import (
    ExtractionIssue,
    IssueCategory,
    ResolutionAction,
    RunStatus,
    Severity,
    Stage,
)
from ..validation.checks import overall_status, validate_facts
from .state import GraphDeps, NodeUpdate, ReaderState, RunOptions


class ReaderNodes:
    def __init__(self, deps: GraphDeps) -> None:
        self.deps = deps

    @staticmethod
    def _issues(state: ReaderState) -> list[ExtractionIssue]:
        return list(state.get("issues") or [])

    def load_finreporting(self, state: ReaderState) -> NodeUpdate:
        """Run the vendored FinReporting extractor and normalise its output."""
        options = state.get("options") or RunOptions()
        issues = self._issues(state)
        symbol = (options.symbol or "").upper()
        market = options.market
        if not symbol:
            return {
                "stage": Stage.FAILED.value,
                "status": RunStatus.FAILED,
                "error": "missing ticker symbol",
            }
        try:
            sources: list[PdfSource] = []
            workdir = Path("out/finreporting")
            source_options = {}
            if market == "cn":
                workdir /= state.get("run_id", "run")
                source_options["on_pdf_source"] = sources.append
            xlsx = finreporting.run_extraction(
                market,
                symbol=symbol,
                cik=options.cik,
                pdf=options.pdf,
                xbrl_zip=options.xbrl_zip,
                workdir=workdir,
                **source_options,
            )
            facts, fr_issues, document = finreporting.to_facts(
                xlsx, market=market, source_name=f"{symbol} ({market.upper()} FinReporting)", symbol=symbol
            )
        except finreporting.FinReportingError as exc:
            issues.append(
                ExtractionIssue(
                    issue_id="I0001",
                    stage="load",
                    severity=Severity.ERROR,
                    category=IssueCategory.PARSE_ERROR,
                    code="FINREPORTING_FAILED",
                    message=str(exc)[:500],
                    resolution_action=ResolutionAction.ABORT,
                )
            )
            return {
                "issues": issues,
                "stage": Stage.FAILED.value,
                "status": RunStatus.FAILED,
                "error": str(exc)[:500],
            }
        return {
            "document": document,
            "pdf_source": sources[0] if sources else None,
            "facts": facts,
            "issues": issues + fr_issues,
            "stage": Stage.LOAD.value,
        }

    def validate(self, state: ReaderState) -> NodeUpdate:
        document = state.get("document")
        facts = list(state.get("facts") or [])
        if document is None:
            return {"stage": Stage.FAILED.value, "status": RunStatus.FAILED, "error": "no document"}
        outcome = validate_facts(facts, document, self.deps.taxonomy)
        return {
            "issues": list(state.get("issues") or []) + outcome.issues,
            "coverage": outcome.coverage,
            "stats": outcome.stats,
            "status": overall_status(facts, outcome),
            "stage": Stage.VALIDATE.value,
        }

    def export_result(self, state: ReaderState) -> NodeUpdate:
        options = state.get("options") or RunOptions()
        result = build_result(
            run_id=state.get("run_id", "run"),
            deps=self.deps,
            options=options,
            document=state.get("document"),
            facts=list(state.get("facts") or []),
            issues=list(state.get("issues") or []),
            coverage=dict(state.get("coverage") or {}),
            stats=dict(state.get("stats") or {}),
            logs=list(state.get("logs") or []),
            durations=dict(state.get("durations") or {}),
            status=state.get("status") or RunStatus.FAILED,
            error=state.get("error"),
        )
        if options.output_path:
            from ..export.json_export import write_result

            write_result(result, options.output_path)
        return {"result": result, "stage": Stage.DONE.value}

    def fail_run(self, state: ReaderState) -> NodeUpdate:
        return {
            "status": RunStatus.FAILED,
            "stage": Stage.FAILED.value,
            "error": state.get("error") or "run aborted",
        }


__all__ = ["ReaderNodes"]
