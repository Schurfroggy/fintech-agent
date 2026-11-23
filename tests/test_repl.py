"""Interactive shell: drive it with an explicit command list (no TTY needed)."""

from __future__ import annotations

import io
import json
from pathlib import Path

from rich.console import Console

from finreader.config import Settings
from finreader.export.json_export import load_result
from finreader.repl import ReaderShell, _apply_manual_mapping

ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "schemas" / "mock_reader_result.json"


def make_shell() -> tuple[ReaderShell, io.StringIO]:
    buffer = io.StringIO()
    console = Console(file=buffer, width=140, force_terminal=False, highlight=False)
    shell = ReaderShell(Settings(use_llm="off", _env_file=None), console=console)
    return shell, buffer


def test_open_and_status(sample_pdf) -> None:
    shell, out = make_shell()
    shell.run([f"open {sample_pdf}", "status", "quit"])
    text = out.getvalue()
    assert "92 facts" in text
    assert "ACME" in text
    assert "bye" in text


def test_show_statement_and_fact(sample_pdf) -> None:
    shell, out = make_shell()
    shell.run([f"open {sample_pdf}", "show bs 2025", "fact total_assets", "quit"])
    text = out.getvalue()
    assert "balance_sheet" in text
    assert "110,000,000,000" in text  # 2025 total assets, scale applied


def test_fact_detail_includes_evidence(sample_pdf) -> None:
    shell, out = make_shell()
    shell.run([f"open {sample_pdf}"])
    fact_id = shell.state.result.report.all_facts[0].fact_id
    out.truncate(0)
    out.seek(0)
    shell.run([f"fact {fact_id}", "quit"])
    text = out.getvalue()
    assert "evidence" in text
    assert "pdfplumber" in text


def test_unknown_command_is_survivable(sample_pdf) -> None:
    shell, out = make_shell()
    shell.run(["open /definitely/missing.pdf", "nonsense", "quit"])
    text = out.getvalue()
    assert "not found" in text
    # Free text falls through to the chat agent; without a key (or a document) the
    # shell says so instead of crashing or pretending to understand.
    assert ("不是命令" in text) or ("not a command" in text) or ("nothing loaded" in text)


def test_ask_without_llm_explains_itself(sample_pdf) -> None:
    shell, out = make_shell()
    shell.run([f"open {sample_pdf}", "ask what was total assets?", "quit"])
    assert "LLM disabled" in out.getvalue()


def test_manual_mapping_resolves_a_review_item(tmp_path) -> None:
    shell, out = make_shell()
    shell.state.result = load_result(MOCK)
    shell.run(["review", "resolve R0002 deferred_revenue", "export " + str(tmp_path / "mapped.json"), "quit"])

    result = shell.state.result
    fact = next(f for f in result.report.all_facts if f.fact_id == "F-007")
    assert fact.canonical_name == "deferred_revenue"
    assert fact.mapping_method.value == "manual"
    assert fact.review_required is False
    item = next(r for r in result.review_queue if r.review_id == "R0002")
    assert item.status == "resolved"

    written = json.loads((tmp_path / "mapped.json").read_text())
    assert any(
        f["canonical_name"] == "deferred_revenue"
        for st in written["report"]["statements"]
        for f in st["facts"]
    )


def test_resolve_rejects_wrong_statement(sample_pdf) -> None:
    shell, out = make_shell()
    shell.state.result = load_result(MOCK)
    shell.run(["resolve R0002 total_assets", "quit"])
    text = out.getvalue()
    # total_assets belongs to balance_sheet and F-007 is in balance_sheet, so this is
    # accepted; use a cash-flow-only concept to trigger the guard.
    shell, out = make_shell()
    shell.state.result = load_result(MOCK)
    shell.run(["resolve R0002 net_cash_from_operating_activities", "quit"])
    assert "belongs to cash_flow_statement" in out.getvalue()


def test_apply_manual_mapping_is_pure() -> None:
    original = load_result(MOCK)
    updated = _apply_manual_mapping(original, "F-007", "deferred_revenue", "R0002")
    assert original.report.all_facts[6].canonical_name is None  # untouched copy
    assert updated.report.all_facts[6].canonical_name == "deferred_revenue"
    assert updated.metrics.facts_unmapped == original.metrics.facts_unmapped - 1


class FakeRouter:
    """Injected LLM that only knows how to route."""

    enabled = True

    def __init__(self, command: str, args: str = "") -> None:
        self.command = command
        self.args = args

    def complete_json(self, system, user, schema, *, purpose="unknown"):
        from finreader.llm.prompts import RouteModel
        from finreader.models import LLMUsage

        if schema is RouteModel or getattr(schema, "__name__", "") == "RouteModel":
            return RouteModel(command=self.command, args=self.args, confidence=0.9, why="fake"), LLMUsage(calls=1)
        return None, LLMUsage()


def make_shell_with_router(command: str, args: str = "") -> tuple[ReaderShell, io.StringIO]:
    import dataclasses

    from finreader.graph.builder import build_deps

    buffer = io.StringIO()
    console = Console(file=buffer, width=140, force_terminal=False, highlight=False)
    deps = dataclasses.replace(build_deps(Settings(use_llm="off", _env_file=None)), llm=FakeRouter(command, args))
    shell = ReaderShell(Settings(use_llm="off", _env_file=None), console=console, deps=deps)
    shell.state.result = load_result(MOCK)
    return shell, buffer


def test_do_routes_to_whitelisted_command() -> None:
    shell, out = make_shell_with_router("show", "bs")
    shell.run(["do 看一下资产负债表", "quit"])
    text = out.getvalue()
    assert "→ show bs" in text
    assert "balance_sheet" in text


def test_do_refuses_commands_outside_the_whitelist() -> None:
    shell, out = make_shell_with_router("open /etc/passwd")
    shell.run(["do 打开系统文件", "quit"])
    text = out.getvalue()
    assert "cannot do that" in text
    assert "/etc/passwd" not in text.replace("cannot do that with this shell (fake). ", "")


def test_do_refuses_resolve_because_it_mutates() -> None:
    shell, out = make_shell_with_router("resolve", "R0002 deferred_revenue")
    shell.run(["do 把 R0002 改成 deferred_revenue", "quit"])
    assert "cannot do that" in out.getvalue()


def test_do_without_llm_is_explicit() -> None:
    shell, out = make_shell()
    shell.state.result = load_result(MOCK)
    shell.run(["do 看看现金流", "quit"])
    assert "LLM disabled" in out.getvalue()
