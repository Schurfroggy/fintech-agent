"""LangGraph wiring: explicit nodes, conditional edges, bounded retries, checkpoints."""

from __future__ import annotations

import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph

from ..config import Settings
from ..llm.client import DeepSeekLLMClient
from ..llm.prompts import make_llm_mapper
from ..mapping import CanonicalMapper, load_taxonomy
from ..models import LLMUsage, NodeLog, ResolutionAction, RunStatus, Stage
from ..validation.checks import overall_status
from .nodes import ReaderNodes
from .state import GraphDeps, ReaderState, RunOptions

NODE_SEQUENCE = (
    "load_document",
    "parse_document",
    "classify_statements",
    "extract_facts",
    "map_concepts",
    "validate_extraction",
    "human_review",
    "export_result",
)

#: Where the control loop may hand control next.
ROUTE_TARGETS = {
    "again": "validate_extraction",
    "export": "export_result",
    "manual_review": "human_review",
    "retry_parse": "parse_document",
    "retry_extract": "extract_facts",
    "retry_mapping": "map_concepts",
    "abort": "fail_run",
}


def build_deps(settings: Settings | None = None) -> GraphDeps:
    settings = settings or Settings()
    taxonomy = load_taxonomy()
    llm = DeepSeekLLMClient(settings) if settings.llm_enabled() else _NullLLM()
    mapper = CanonicalMapper(
        taxonomy=taxonomy,
        fuzzy_threshold=settings.fuzzy_threshold,
        min_confidence=settings.min_mapping_confidence,
        llm_mapper=make_llm_mapper(llm) if llm.enabled else None,
    )
    return GraphDeps(settings=settings, taxonomy=taxonomy, mapper=mapper, llm=llm)


class _NullLLM:
    """Zero-cost stand-in so the graph never needs ``if llm is None`` checks."""

    enabled = False
    usage = LLMUsage()

    def complete_json(self, system: str, user: str, schema, *, purpose: str = "unknown"):  # noqa: ANN001
        return None, LLMUsage()


def _timed(name: str, fn: Callable[[ReaderState], dict]) -> Callable[[ReaderState], dict]:
    """Wrap a node with timing + structured logging (requirement: node logs)."""

    def wrapped(state: ReaderState) -> dict:
        started = datetime.now().astimezone()
        t0 = time.perf_counter()
        status = "ok"
        error: str | None = None
        try:
            update = fn(state) or {}
        except GraphBubbleUp:
            # ``interrupt()`` and LangGraph control-flow signals must propagate,
            # otherwise a human-in-the-loop pause is silently swallowed.
            raise
        except Exception as exc:  # noqa: BLE001 - a node crash must surface as a failed run
            error = f"{type(exc).__name__}: {exc}"
            status = "failed"
            update = {
                "error": error,
                "status": RunStatus.FAILED,
                "stage": Stage.FAILED.value,
                "route": ResolutionAction.ABORT.value,
            }
        duration = time.perf_counter() - t0

        logs = list(state.get("logs") or [])
        counters = {
            key: len(value)
            for key, value in update.items()
            if key in {"facts", "blocks", "issues", "review_items"} and isinstance(value, list)
        }
        logs.append(
            NodeLog(
                node=name,
                started_at=started,
                duration_ms=round(duration * 1000, 2),
                status=status,
                counters=counters,
                error=error,
                message=_node_message(name, update),
            )
        )
        durations = dict(state.get("durations") or {})
        durations[name] = durations.get(name, 0.0) + duration
        update["logs"] = logs
        update["durations"] = durations
        if update.get("result") is not None:
            # The exported artefact should show the node that produced it, too.
            result = update["result"]
            update["result"] = result.model_copy(
                update={"pipeline": result.pipeline.model_copy(update={"nodes": logs})}
            )
        return update

    return wrapped


def _node_message(name: str, update: dict) -> str | None:
    if name == "classify_statements":
        blocks = update.get("blocks") or []
        return "statements: " + ", ".join(sorted(b.statement.value for b in blocks)) if blocks else "no statements"
    if name == "extract_facts":
        facts = update.get("facts") or []
        return f"{len(facts)} facts extracted"
    if name == "map_concepts":
        facts = update.get("facts") or []
        mapped = sum(1 for f in facts if f.canonical_name)
        return f"{mapped}/{len(facts)} mapped"
    if name == "validate_extraction":
        issues = update.get("issues") or []
        review = update.get("review_items") or []
        return f"{len(issues)} issues, {len(review)} review items, route={update.get('route')}"
    if name == "export_result":
        return f"status={update.get('status')}"
    return None


def route_entry(state: ReaderState) -> str:
    options = state.get("options")
    return "finreporting" if getattr(options, "engine", "native") == "finreporting" else "native"


def route_after_load(state: ReaderState) -> str:
    return "fail" if state.get("status") == RunStatus.FAILED else "next"


def route_after_parse(state: ReaderState) -> str:
    return "fail" if state.get("status") == RunStatus.FAILED else "next"


def route_after_validation(state: ReaderState) -> str:
    """Kept for pipeline-only mode and tests; the loop uses ``route_after_agent``."""
    legacy = {
        ResolutionAction.NONE.value: "export_result",
        ResolutionAction.MANUAL_REVIEW.value: "human_review",
        ResolutionAction.RETRY_PARSE.value: "parse_document",
        ResolutionAction.RETRY_EXTRACT.value: "extract_facts",
        ResolutionAction.RETRY_MAPPING.value: "map_concepts",
        ResolutionAction.ABORT.value: "fail_run",
    }
    return legacy.get(state.get("route") or ResolutionAction.NONE.value, "export_result")


def route_after_agent(state: ReaderState) -> str:
    return ROUTE_TARGETS.get(str(state.get("route") or "export"), "export_result")


def build_graph(deps: GraphDeps, checkpointer: Any | None = None):
    nodes = ReaderNodes(deps)
    graph: StateGraph = StateGraph(ReaderState)

    graph.add_node("load_document", _timed("load_document", nodes.load_document))
    graph.add_node("load_finreporting", _timed("load_finreporting", nodes.load_finreporting))
    graph.add_node("parse_document", _timed("parse_document", nodes.parse_document))
    graph.add_node("classify_statements", _timed("classify_statements", nodes.classify_statements))
    graph.add_node("extract_facts", _timed("extract_facts", nodes.extract_facts))
    graph.add_node("map_concepts", _timed("map_concepts", nodes.map_concepts))
    graph.add_node("validate_extraction", _timed("validate_extraction", nodes.validate_extraction))
    graph.add_node("agent_step", _timed("agent_step", nodes.agent_step))
    graph.add_node("human_review", _timed("human_review", nodes.human_review))
    graph.add_node("export_result", _timed("export_result", nodes.export_result))
    graph.add_node("fail_run", _timed("fail_run", nodes.fail_run))

    graph.add_conditional_edges(
        START, route_entry, {"native": "load_document", "finreporting": "load_finreporting"}
    )
    graph.add_edge("load_finreporting", "validate_extraction")
    graph.add_conditional_edges(
        "load_document",
        route_after_load,
        {"fail": "fail_run", "next": "parse_document"},
    )
    graph.add_conditional_edges(
        "parse_document",
        route_after_parse,
        {"fail": "fail_run", "next": "classify_statements"},
    )
    graph.add_edge("classify_statements", "extract_facts")
    graph.add_edge("extract_facts", "map_concepts")
    graph.add_edge("map_concepts", "validate_extraction")
    graph.add_edge("validate_extraction", "agent_step")
    graph.add_conditional_edges(
        "agent_step",
        route_after_agent,
        {target: target for target in set(ROUTE_TARGETS.values())},
    )
    graph.add_edge("human_review", "export_result")
    graph.add_edge("export_result", END)
    graph.add_edge("fail_run", "export_result")

    return graph.compile(checkpointer=checkpointer)


def make_checkpointer(kind: str = "memory", path: str | Path = "out/checkpoints.sqlite") -> Any | None:
    """``memory`` (default), ``sqlite`` (durable), or ``none``."""
    if kind == "none":
        return None
    if kind == "memory":
        from langgraph.checkpoint.memory import InMemorySaver

        return InMemorySaver()
    if kind == "sqlite":
        from langgraph.checkpoint.sqlite import SqliteSaver

        db = Path(path)
        db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db), check_same_thread=False)
        return SqliteSaver(conn)
    raise ValueError(f"unknown checkpointer kind: {kind}")


def run_reader(
    input_path: str | Path,
    *,
    options: RunOptions | None = None,
    settings: Settings | None = None,
    checkpointer: str = "memory",
    thread_id: str | None = None,
    deps: GraphDeps | None = None,
) -> ReaderState:
    """One-shot helper used by the CLI and tests. Returns the final graph state."""
    deps = deps or build_deps(settings)
    options = options or RunOptions(
        use_llm=deps.settings.llm_enabled(),
        max_retries=deps.settings.max_retries,
        review_mode=deps.settings.review_mode,
        max_pages=deps.settings.max_pages,
    )
    saver = make_checkpointer(checkpointer)
    graph = build_graph(deps, saver)
    run_id = datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    thread = thread_id or run_id
    initial: ReaderState = {
        "run_id": run_id,
        "input_path": str(input_path),
        "options": options,
        "issues": [],
        "facts": [],
        "blocks": [],
        "review_items": [],
        "attempts": {},
        "logs": [],
        "durations": {},
        "llm_usage": LLMUsage(),
        "agent_trace": [],
        "stage": Stage.INIT.value,
        "checkpointer": checkpointer,  # type: ignore[typeddict-unknown-key]
    }
    config = {"configurable": {"thread_id": thread}, "recursion_limit": 50}
    final = graph.invoke(initial, config)
    return final


__all__ = [
    "NODE_SEQUENCE",
    "ROUTE_TARGETS",
    "build_deps",
    "build_graph",
    "make_checkpointer",
    "route_after_load",
    "route_entry",
    "route_after_parse",
    "route_after_validation",
    "run_reader",
    "overall_status",
]
