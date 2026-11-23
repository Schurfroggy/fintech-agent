"""LLM-driven decision loop built on LangChain v1 ``create_agent``.

Why a framework here: the loop (model -> tool call -> observe -> repeat) is generic
and easy to get wrong. LangChain's agent runtime owns that control flow, budget
(``recursion_limit``), message state and tracing; we only supply deterministic
tools and the success criteria.

The tools are the *same* actions the deterministic policy uses, so switching modes
cannot change what the system is allowed to do — only who picks the next action.
"""

from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool as lc_tool

from ..models import AgentStep
from .policy import GOAL
from .state_types import ToolContext
from .tools import AgentTools

SYSTEM_PROMPT = f"""\
You are the recovery controller of a financial-report reader.

Goal: {GOAL}

Rules:
- Every number comes from deterministic tools. You never read or compute values.
- Call at most one tool per turn, then stop and let the state be re-validated.
- Do not repeat a tool that already failed; try the next strategy or escalate.
- If a conflict needs a human judgement, call escalate_to_human. Do not guess.
- When the goal is met, reply with a short sentence and call no tool.
"""

_TOOL_TO_ACTION = {
    "locate_statement_by_content": "content_classify",
    "reparse_with_table_detection": "alt_parse",
    "relax_mapping": "relax_mapping",
    "map_labels_with_llm": "llm_map",
    "escalate_to_human": "escalate",
}


def default_model(settings) -> BaseChatModel:  # noqa: ANN001 - Settings import avoided for testability
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.deepseek_api_key,
        base_url=settings.llm_base_url,
        temperature=0.0,
        max_tokens=settings.llm_max_tokens,
        timeout=settings.llm_timeout_s,
    )


def _make_tools(ctx: ToolContext, session: dict[str, Any]) -> list:
    tools = AgentTools(ctx)

    def _run(action: str) -> str:
        result = tools.execute(action, session)
        if result.ok:
            session.update(result.update)
        return result.observation

    @lc_tool
    def locate_statement_by_content() -> str:
        """Locate a primary statement on a page whose heading was not recognised.

        Use when one of the three statements is missing and the document is a PDF.
        """
        return _run("content_classify")

    @lc_tool
    def reparse_with_table_detection() -> str:
        """Re-parse the PDF preferring ruled tables and looser line grouping.

        Use when statements are found but rows/amounts look incomplete.
        """
        return _run("alt_parse")

    @lc_tool
    def relax_mapping() -> str:
        """Retry only the unmapped labels with a lower fuzzy threshold (flagged for review)."""
        return _run("relax_mapping")

    @lc_tool
    def map_labels_with_llm() -> str:
        """Ask the LLM to adjudicate unmapped labels against the closed canonical taxonomy."""
        return _run("llm_map")

    @lc_tool
    def escalate_to_human(reason: str) -> str:
        """Stop the loop and hand the remaining problems to a human reviewer."""
        return _run("escalate") + f" ({reason})"

    return [locate_statement_by_content, reparse_with_table_detection, relax_mapping, map_labels_with_llm, escalate_to_human]


def bootstrap_message(state: dict[str, Any], deficits_summary: str, budget: int) -> str:
    blocks = state.get("blocks") or []
    facts = state.get("facts") or []
    found = ", ".join(sorted({b.statement.value for b in blocks})) or "none"
    return (
        f"Document: {state.get('input_path')}\n"
        f"Statements found: {found}\n"
        f"Facts extracted: {len(facts)}\n"
        f"Outstanding deficits: {deficits_summary}\n"
        f"Remaining tool budget: {budget}\n"
        "Pick the single most useful tool for the most severe deficit."
    )


def run_llm_loop(
    ctx: ToolContext,
    state: dict[str, Any],
    *,
    model: BaseChatModel | None = None,
    budget: int = 3,
    deficits_summary: str = "unknown",
) -> tuple[dict[str, Any], list[AgentStep], str]:
    """Run one LLM-controlled turn. Returns (state updates, trace, route)."""
    from langchain.agents import create_agent

    session: dict[str, Any] = dict(state)
    agent = create_agent(
        model or default_model(ctx.settings),
        tools=_make_tools(ctx, session),
        system_prompt=SYSTEM_PROMPT,
    )
    result = agent.invoke(
        {"messages": [HumanMessage(content=bootstrap_message(state, deficits_summary, budget))]},
        config={"recursion_limit": 2 * budget + 4},
    )
    messages = result.get("messages", [])
    trace: list[AgentStep] = []
    step_no = 0
    pending: dict[str, str] = {}
    for message in messages:
        if isinstance(message, AIMessage) and getattr(message, "tool_calls", None):
            for call in message.tool_calls:
                step_no += 1
                action = _TOOL_TO_ACTION.get(call["name"], call["name"])
                pending[call["id"]] = action
                trace.append(
                    AgentStep(
                        step=step_no,
                        action=action,
                        rationale=f"LLM chose {call['name']}",
                        observation="",
                        ok=True,
                        started_at=_now(),
                        duration_ms=0.0,
                    )
                )
        elif isinstance(message, ToolMessage):
            action = pending.get(getattr(message, "tool_call_id", ""))
            for item in reversed(trace):
                if item.action == action and not item.observation:
                    item.observation = str(message.content)[:500]
                    break

    updates = {key: session[key] for key in ("blocks", "facts", "issues", "parsed") if key in session}
    escalated = session.get("route") == "manual_review" and any(s.action == "escalate" for s in trace)
    route = "manual_review" if escalated else ("again" if trace else "export")
    return updates, trace, route


def _now():  # pragma: no cover - trivial
    from datetime import datetime

    return datetime.now().astimezone()


__all__ = ["SYSTEM_PROMPT", "bootstrap_message", "default_model", "run_llm_loop"]
