"""Conversational shell: tools over the loaded result + a LangChain agent loop."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from rich.console import Console

from finreader.chat_agent import ChatAgent
from finreader.config import Settings
from finreader.export.json_export import load_result

ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "schemas" / "mock_reader_result.json"


class FakeToolModel(FakeMessagesListChatModel):
    """Scripted model that can call tools (LangChain needs bind_tools to exist)."""

    def bind_tools(self, tools, **kwargs):  # noqa: ANN001, ANN003
        return self


class Holder:
    def __init__(self, result):
        self.result = result


def make_agent(responses=None, holder=None):
    holder = holder or Holder(load_result(MOCK))
    settings = Settings(use_llm="off", _env_file=None)
    model = FakeToolModel(responses=responses or [AIMessage(content="ok")])
    agent = ChatAgent(settings, lambda: holder.result, lambda r: setattr(holder, "result", r), model=model)
    tools = {t.name: t for t in agent.build_tools()}
    return agent, tools, holder


def test_document_info_tool() -> None:
    _, tools, _ = make_agent()
    out = tools["document_info"].invoke({})
    assert "example_annual_report_2025.pdf" in out
    assert "balance_sheet:9" in out


def test_show_statement_tool_returns_values() -> None:
    _, tools, _ = make_agent()
    out = tools["show_statement"].invoke({"statement": "bs", "period": "2025-12-31"})
    assert "Total assets" in out
    assert "500,000,000,000" in out


def test_find_and_get_fact_tools() -> None:
    _, tools, _ = make_agent()
    found = tools["find_facts"].invoke({"query": "total assets"})
    assert "F-003" in found
    detail = tools["get_fact"].invoke({"fact_id": "F-003"})
    assert "evidence" in detail and "canonical=total_assets" in detail


def test_read_tool_passes_market_and_local_path(monkeypatch) -> None:
    import finreader.graph.builder as builder

    captured = {}
    holder = Holder(None)
    from finreader.export.json_export import load_result

    def fake_run_reader(symbol, *, options=None, settings=None, **kw):  # noqa: ANN001
        captured["symbol"] = symbol
        captured["market"] = options.market
        captured["pdf"] = options.pdf
        return {"result": load_result(MOCK)}

    monkeypatch.setattr(builder, "run_reader", fake_run_reader)
    settings = Settings(use_llm="off", _env_file=None)
    agent = ChatAgent(
        settings,
        lambda: holder.result,
        lambda r: setattr(holder, "result", r),
        model=FakeToolModel(responses=[AIMessage(content="ok")]),
    )
    tool = {t.name: t for t in agent.build_tools()}["read_sec_filing"]
    out = tool.invoke({"symbol": "300750", "market": "cn", "local_path": "/tmp/a.pdf"})
    assert captured == {"symbol": "300750", "market": "cn", "pdf": "/tmp/a.pdf"}
    assert "loaded" in out


def test_conversation_runs_tool_then_answers() -> None:
    responses = [
        AIMessage(
            content="",
            tool_calls=[{"name": "show_statement", "args": {"statement": "cf", "period": "FY2025"}, "id": "c1"}],
        ),
        AIMessage(content="经营现金流是 150,000,000,000 美元（FY2025，第 46 页）。"),
    ]
    agent, _, _ = make_agent(responses)
    answer = agent.ask("现金流里经营现金流是多少？")
    assert "150,000,000,000" in answer
    assert any(type(m).__name__ == "ToolMessage" for m in agent.history)


def test_conversation_keeps_context_for_followups() -> None:
    responses = [
        AIMessage(content="总资产是 500,000,000,000（p42）。"),
        AIMessage(content="上一句已给出：500,000,000,000（p42）。"),
    ]
    agent, _, _ = make_agent(responses)
    first = agent.ask("总资产多少？")
    second = agent.ask("那再确认一下？")
    assert "500,000,000,000" in first
    assert isinstance(second, str) and second
    # history grew: 2 human turns + 2 assistant turns
    assert sum(1 for m in agent.history if type(m).__name__ == "HumanMessage") == 2


def test_free_text_in_shell_uses_the_agent(monkeypatch) -> None:
    from finreader.repl import ReaderShell

    buffer = io.StringIO()
    console = Console(file=buffer, width=140, force_terminal=False, highlight=False)
    shell = ReaderShell(Settings(use_llm="off", _env_file=None), console=console)
    shell.state.result = load_result(MOCK)

    class StubAgent:
        def ask(self, text):
            return f"answer to: {text}"

    monkeypatch.setattr(shell, "_ensure_agent", lambda: StubAgent())
    shell.run(["这份报告是哪家公司？", "quit"])
    text = buffer.getvalue()
    assert "answer to: 这份报告是哪家公司？" in text
    assert "assistant" in text


def test_read_sec_filing_is_registered_as_a_tool() -> None:
    agent, tools, _ = make_agent()
    assert "read_sec_filing" in tools
    assert "read_sec_filing" in {t.name for t in agent.build_tools()}


def test_agent_can_fetch_a_filing_itself(monkeypatch) -> None:
    """The agent decides to call FinReporting, then answers over the loaded result."""
    import finreader.graph.builder as builder

    holder = Holder(None)

    def fake_run_reader(symbol, *, options=None, settings=None, checkpointer=None, **kw):  # noqa: ANN001
        assert symbol == "AAPL"
        return {"result": load_result(MOCK)}

    monkeypatch.setattr(builder, "run_reader", fake_run_reader)

    responses = [
        AIMessage(content="", tool_calls=[{"name": "read_sec_filing", "args": {"symbol": "AAPL"}, "id": "c1"}]),
        AIMessage(content="已加载 AAPL，总资产 500,000,000,000（p42）。"),
    ]
    settings = Settings(use_llm="off", _env_file=None)
    agent = ChatAgent(settings, lambda: holder.result, lambda r: setattr(holder, "result", r), model=FakeToolModel(responses=responses))

    answer = agent.ask("帮我读一下 AAPL 的 10-K")
    assert holder.result is not None
    assert "AAPL" in answer
    tool_messages = [m for m in agent.history if type(m).__name__ == "ToolMessage"]
    assert tool_messages and "loaded AAPL" in str(tool_messages[0].content)


def test_ask_without_document_explains_when_fetching_is_unavailable() -> None:
    holder = Holder(None)
    settings = Settings(use_llm="off", _env_file=None)
    agent = ChatAgent(
        settings,
        lambda: holder.result,
        lambda r: setattr(holder, "result", r),
        model=FakeToolModel(responses=[AIMessage(content="ok")]),
    )
    agent._can_fetch = False
    assert "open <file>" in agent.ask("总资产多少？")
