"""Interactive shell: deterministic commands, offline."""

from __future__ import annotations

import io

from rich.console import Console

from finreader.config import Settings
from finreader.repl import ReaderShell


def make_shell():
    buffer = io.StringIO()
    shell = ReaderShell(
        Settings(use_llm="off", _env_file=None),
        console=Console(file=buffer, width=140, force_terminal=False, highlight=False),
    )
    return shell, buffer


def test_open_json_and_inspect(mock_result_json) -> None:
    shell, out = make_shell()
    shell.run([f"open {mock_result_json}", "statements", "show bs", "quit"])
    text = out.getvalue()
    assert "loaded" in text
    assert "balance_sheet" in text
    assert "Total assets" in text
    assert "bye" in text


def test_fact_detail_shows_evidence(mock_result_json) -> None:
    shell, out = make_shell()
    shell.run([f"open {mock_result_json}", "fact total assets", "quit"])
    text = out.getvalue()
    assert "evidence" in text
    assert "pdfplumber" in text


def test_read_ticker_is_offline_testable(monkeypatch) -> None:
    from finreader.export.json_export import load_result
    from finreader.models import ReaderResult

    mock = load_result("schemas/mock_reader_result.json")
    calls = {}

    def fake_run_reader(symbol, **kwargs):
        calls["symbol"] = symbol
        return {"result": mock}

    monkeypatch.setattr("finreader.repl.run_reader", fake_run_reader)
    shell, out = make_shell()
    shell.run(["read aapl", "status", "quit"])
    assert calls["symbol"] == "AAPL"
    assert "AAPL" in out.getvalue().upper()


def test_free_text_without_key_is_explicit(mock_result_json) -> None:
    shell, out = make_shell()
    shell.run([f"open {mock_result_json}", "总资产多少？", "quit"])
    assert "DEEPSEEK_API_KEY" in out.getvalue()


def test_missing_file_is_reported() -> None:
    shell, out = make_shell()
    shell.run(["open /definitely/missing.json", "quit"])
    assert "not found" in out.getvalue()
