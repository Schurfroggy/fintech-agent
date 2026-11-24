"""Graph wiring: extract and export the reader result, then run the audit."""

from __future__ import annotations

import time
import uuid
from datetime import datetime
from functools import partial
from typing import Callable

from langgraph.graph import END, START, StateGraph

from ..audit.workflow import audit_after_export
from ..concepts import load_taxonomy
from ..config import Settings
from ..filing_source import SecHtmlSource
from ..models import NodeLog, RunStatus, Stage
from .nodes import ReaderNodes
from .state import GraphDeps, ReaderState, RunOptions


def build_deps(settings: Settings | None = None) -> GraphDeps:
    return GraphDeps(settings=settings or Settings(), taxonomy=load_taxonomy())


def _timed(name: str, fn: Callable[[ReaderState], dict]) -> Callable[[ReaderState], dict]:
    def wrapped(state: ReaderState) -> dict:
        started = datetime.now().astimezone()
        t0 = time.perf_counter()
        status = "ok"
        error = None
        try:
            update = fn(state) or {}
        except Exception as exc:  # noqa: BLE001 - surface as a failed run, never crash the CLI
            error = f"{type(exc).__name__}: {exc}"
            status = "failed"
            update = {"error": error, "status": RunStatus.FAILED, "stage": Stage.FAILED.value}
        duration = time.perf_counter() - t0
        logs = list(state.get("logs") or [])
        logs.append(
            NodeLog(
                node=name,
                started_at=started,
                duration_ms=round(duration * 1000, 2),
                status=status,
                counters={
                    k: len(v)
                    for k, v in update.items()
                    if k in {"facts", "issues"} and isinstance(v, list)
                },
                error=error,
            )
        )
        durations = dict(state.get("durations") or {})
        durations[name] = durations.get(name, 0.0) + duration
        update["logs"] = logs
        update["durations"] = durations
        if update.get("result") is not None:
            result = update["result"]
            update["result"] = result.model_copy(
                update={"pipeline": result.pipeline.model_copy(update={"nodes": logs})}
            )
        return update

    return wrapped


def route_after_load(state: ReaderState) -> str:
    return "fail" if state.get("status") is RunStatus.FAILED else "next"


def build_graph(deps: GraphDeps, checkpointer=None):
    nodes = ReaderNodes(deps)
    graph = StateGraph(ReaderState)
    graph.add_node("load_finreporting", _timed("load_finreporting", nodes.load_finreporting))
    graph.add_node("validate", _timed("validate", nodes.validate))
    graph.add_node("export_result", _timed("export_result", nodes.export_result))
    graph.add_node("audit_result", partial(audit_after_export, taxonomy=deps.taxonomy))
    graph.add_node("fail_run", _timed("fail_run", nodes.fail_run))

    graph.add_edge(START, "load_finreporting")
    graph.add_conditional_edges(
        "load_finreporting", route_after_load, {"fail": "export_result", "next": "validate"}
    )
    graph.add_edge("validate", "export_result")
    graph.add_edge("export_result", "audit_result")
    graph.add_edge("audit_result", END)
    return graph.compile(checkpointer=checkpointer)


def run_reader(
    symbol: str,
    *,
    options: RunOptions | None = None,
    settings: Settings | None = None,
    deps: GraphDeps | None = None,
    checkpointer=None,
    sec_source: SecHtmlSource | None = None,
) -> ReaderState:
    deps = deps or build_deps(settings)
    options = options or RunOptions(symbol=symbol)
    options = options.model_copy(update={"symbol": options.symbol or symbol})
    run_id = datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    initial: ReaderState = {
        "run_id": run_id,
        "options": options,
        "issues": [],
        "facts": [],
        "logs": [],
        "durations": {},
        "stage": Stage.INIT.value,
    }
    if sec_source is not None and options.market == "us":
        initial["sec_source"] = sec_source
    graph = build_graph(deps, checkpointer)
    config = {"configurable": {"thread_id": run_id}, "recursion_limit": 25}
    return graph.invoke(initial, config)


__all__ = ["build_deps", "build_graph", "route_after_load", "run_reader"]
