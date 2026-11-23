"""CLI smoke tests (arguments, exit codes, schema round-trip)."""

from __future__ import annotations

from pathlib import Path

from finreader.cli import main

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "data" / "fixtures" / "finreporting" / "AAPL_3statements.xlsx"


def test_version_and_help(capsys) -> None:
    assert main(["--version"]) == 0
    assert main([]) == 1


def test_schema_command(tmp_path) -> None:
    out = tmp_path / "schema.json"
    assert main(["schema", "--out", str(out)]) == 0
    assert out.exists()


def test_edgar_validate_inspect_roundtrip(monkeypatch, tmp_path) -> None:
    import finreader.adapters.finreporting as fr

    monkeypatch.setattr(fr, "run_extraction", lambda market, **kw: FIXTURE)

    out = tmp_path / "aapl.json"
    assert main(["edgar", "AAPL", "--out", str(out)]) == 0
    assert out.exists()
    assert main(["validate", str(out), "--schema", str(tmp_path / "schema.json")]) == 0
    assert main(["inspect", str(out)]) == 0


def test_validate_mock_is_valid(tmp_path) -> None:
    schema = tmp_path / "schema.json"
    assert main(["schema", "--out", str(schema)]) == 0
    assert main(["validate", str(ROOT / "schemas" / "mock_reader_result.json"), "--schema", str(schema)]) == 0
