"""Control flow: failures, bounded retries, and real Human-in-the-loop pauses."""

from __future__ import annotations

import pymupdf
import pytest

from finreader.graph import RunOptions, build_graph, run_reader
from finreader.models import RunStatus


def _blank_pdf(path):
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 72), "This page intentionally contains no financial statements.", fontsize=10)
    doc.save(path)
    doc.close()
    return path


def test_missing_file_fails_fast() -> None:
    state = run_reader("does_not_exist.pdf", options=RunOptions(), checkpointer="none")
    assert state["result"].status is RunStatus.FAILED
    assert any(i.code == "FILE_NOT_FOUND" for i in state["result"].issues)


def test_unsupported_extension_fails(tmp_path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("hello")
    state = run_reader(path, options=RunOptions(), checkpointer="none")
    assert state["result"].status is RunStatus.FAILED
    assert any(i.code == "UNSUPPORTED_EXTENSION" for i in state["result"].issues)


def test_no_statement_document_terminates_within_the_agent_budget(tmp_path) -> None:
    path = _blank_pdf(tmp_path / "blank.pdf")
    state = run_reader(path, options=RunOptions(max_retries=2), checkpointer="none")
    result = state["result"]
    assert result.status in {RunStatus.PARTIAL, RunStatus.FAILED}
    assert len(state.get("agent_trace") or []) <= 6
    assert result.review_queue  # the reviewer is told, rather than silently guessing


def test_retries_are_suppressed_when_max_retries_is_zero(tmp_path) -> None:
    path = _blank_pdf(tmp_path / "blank2.pdf")
    state = run_reader(path, options=RunOptions(max_retries=0), checkpointer="none")
    assert state["attempts"].get("parse", 0) <= 1


def test_interrupt_then_resume(deps, tmp_path) -> None:
    """A genuine LangGraph interrupt(), not a fake pause."""
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    path = _blank_pdf(tmp_path / "blank3.pdf")
    saver = InMemorySaver()
    graph = build_graph(deps, saver)
    config = {"configurable": {"thread_id": "hitl-test"}, "recursion_limit": 50}
    initial = {
        "run_id": "hitl-test",
        "input_path": str(path),
        "options": RunOptions(review_mode="interactive", max_retries=0),
        "issues": [],
        "facts": [],
        "blocks": [],
        "review_items": [],
        "attempts": {},
        "logs": [],
        "durations": {},
        "stage": "init",
    }
    paused = graph.invoke(initial, config)
    assert paused.get("__interrupt__"), "graph should have paused for human review"

    snapshot = graph.get_state(config)
    assert snapshot.next == ("human_review",)

    resumed = graph.invoke(Command(resume={"items": {}}), config)
    assert resumed["result"] is not None
    assert resumed["result"].status in {RunStatus.PARTIAL, RunStatus.FAILED, RunStatus.AWAITING_REVIEW}


def test_auto_mode_never_pauses(deps, tmp_path) -> None:
    path = _blank_pdf(tmp_path / "blank4.pdf")
    graph = build_graph(deps, None)
    state = graph.invoke(
        {
            "run_id": "auto",
            "input_path": str(path),
            "options": RunOptions(review_mode="auto", max_retries=0),
            "issues": [],
            "facts": [],
            "blocks": [],
            "review_items": [],
            "attempts": {},
            "logs": [],
            "durations": {},
            "stage": "init",
        },
        {"recursion_limit": 50},
    )
    assert not state.get("__interrupt__")
    assert state["result"] is not None


@pytest.mark.parametrize("mode", ["auto", "skip"])
def test_review_modes_do_not_block(mode, deps, tmp_path) -> None:
    path = _blank_pdf(tmp_path / f"blank_{mode}.pdf")
    state = run_reader(path, options=RunOptions(review_mode=mode, max_retries=0), checkpointer="none")
    assert state["result"] is not None
