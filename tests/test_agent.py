"""The control loop: deterministic policy, and the LangChain-backed LLM mode."""

from __future__ import annotations

import pytest

from finreader.agent.policy import assess, choose_action
from finreader.config import Settings
from finreader.graph import RunOptions, run_reader
from finreader.models import RunStatus, StatementType

MISSING = "data/samples/acme_missing_heading.pdf"


def _run(path, **settings_kwargs):
    settings = Settings(use_llm="off", _env_file=None, **settings_kwargs)
    state = run_reader(path, options=RunOptions(), settings=settings, checkpointer="none")
    return state, state["result"]


def test_pipeline_alone_misses_the_headingless_statement(sample_pdf) -> None:
    _, result = _run(MISSING, agent_enabled=False)
    found = {s.statement for s in result.report.statements}
    assert StatementType.BALANCE_SHEET not in found
    assert result.status is RunStatus.PARTIAL
    assert result.pipeline.agent_trace == []


def test_agent_recovers_the_missing_statement() -> None:
    state, result = _run(MISSING, agent_enabled=True)
    assert result.status is RunStatus.SUCCESS
    assert len(result.report.statements) == 3
    trace = result.pipeline.agent_trace
    assert [s.action for s in trace] == ["content_classify"]
    assert trace[0].ok
    assert "balance_sheet" in trace[0].observation
    assert result.pipeline.goal  # the goal is recorded with the artefact


def test_agent_stops_immediately_when_the_goal_is_met(sample_pdf) -> None:
    _, result = _run(str(sample_pdf))
    assert result.status is RunStatus.SUCCESS
    assert result.pipeline.agent_trace == []  # fast path, no decisions needed


def test_agent_budget_is_bounded(tmp_path) -> None:
    import pymupdf

    doc = pymupdf.open()
    doc.new_page(width=612, height=792).insert_text((72, 72), "nothing here", fontsize=10)
    path = tmp_path / "blank.pdf"
    doc.save(path)
    doc.close()

    state, result = _run(str(path), max_agent_steps=2)
    assert len(state.get("agent_trace") or []) <= 2
    assert result.status in {RunStatus.PARTIAL, RunStatus.FAILED}


def test_policy_prefers_content_classification_for_a_missing_statement() -> None:
    report = assess([], [], [], [], min_coverage=0.6)
    assert not report.met
    assert choose_action(report, set(), llm_enabled=False) == "content_classify"


def test_policy_does_not_repeat_an_action() -> None:
    report = assess([], [], [], [], min_coverage=0.6)
    assert choose_action(report, {"content_classify"}, llm_enabled=False) == "alt_parse"


def test_conflicts_go_straight_to_a_human() -> None:
    from datetime import date

    from finreader.models import (
        ConsolidationScope,
        Evidence,
        ExtractionMethod,
        ExtractionIssue,
        FinancialFact,
        IssueCategory,
        PeriodType,
        ResolutionAction,
        Severity,
        SourceLocation,
        ValueStatus,
    )

    ev = Evidence(
        evidence_id="E1",
        location=SourceLocation(file="a.pdf", page=1),
        original_text="x",
        parser="t",
        extraction_method=ExtractionMethod.PDF_TEXT_ROW,
    )
    fact = FinancialFact(
        fact_id="F1",
        statement=StatementType.BALANCE_SHEET,
        canonical_name="total_assets",
        original_name="Total assets",
        value="1",
        raw_value_text="1",
        raw_value="1",
        value_status=ValueStatus.PRESENT,
        period_type=PeriodType.INSTANT,
        period_end=date(2025, 12, 31),
        consolidation_scope=ConsolidationScope.CONSOLIDATED,
        source=ev.location,
        evidence=[ev],
        extraction_method=ExtractionMethod.PDF_TEXT_ROW,
    )
    issue = ExtractionIssue(
        issue_id="I1",
        stage="validate",
        severity=Severity.ERROR,
        category=IssueCategory.SOURCE_CONFLICT,
        code="VALUE_CONFLICT",
        message="conflict",
        resolution_action=ResolutionAction.MANUAL_REVIEW,
    )
    from finreader.agent.policy import Deficit, GoalReport

    report = assess([], [fact], [issue], [])
    assert "conflict" in report.kinds()
    conflict_only = GoalReport(met=False, deficits=[Deficit("conflict", 0.9, "conflict")])
    assert choose_action(conflict_only, set(), llm_enabled=False) == "escalate"


def test_llm_mode_uses_langchain_agent_with_our_tools() -> None:
    """Prove the framework loop is wired: a fake tool-calling model drives a real recovery."""
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage

    from finreader.agent.llm_loop import run_llm_loop
    from finreader.agent.state_types import ToolContext
    from finreader.graph.builder import build_deps

    class FakeToolModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):  # noqa: ANN001, ANN003
            return self

    settings = Settings(use_llm="off", _env_file=None, agent_enabled=False)
    deps = build_deps(settings)
    state = run_reader(MISSING, options=RunOptions(), settings=settings, checkpointer="none")
    assert len(state["blocks"]) == 2

    model = FakeToolModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "locate_statement_by_content", "args": {}, "id": "call_1"}],
            ),
            AIMessage(content="recovered"),
        ]
    )
    updates, trace, route = run_llm_loop(
        ToolContext(settings, deps.mapper, deps.llm),
        dict(state),
        model=model,
        budget=2,
        deficits_summary="missing balance_sheet",
    )
    assert [s.action for s in trace] == ["content_classify"]
    assert "balance_sheet" in trace[0].observation
    assert len(updates["blocks"]) == 3
    assert route in {"again", "export"}
