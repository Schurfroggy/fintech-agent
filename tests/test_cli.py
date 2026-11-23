"""CLI smoke tests (argparse wiring + exit codes)."""

from __future__ import annotations

from finreader.cli import main


def test_schema_command(tmp_path) -> None:
    out = tmp_path / "schema.json"
    assert main(["schema", "--out", str(out)]) == 0
    assert out.exists()


def test_run_validate_inspect_roundtrip(sample_pdf, tmp_path) -> None:
    out = tmp_path / "result.json"
    assert main(["run", str(sample_pdf), "--out", str(out)]) == 0
    assert out.exists()
    assert main(["validate", str(out), "--schema", str(tmp_path / "schema.json")]) in (0, 1)
    assert main(["inspect", str(out)]) == 0


def test_run_missing_file_returns_error() -> None:
    assert main(["run", "nope.pdf", "--out", "out/nope.json"]) == 1


def test_version_flag() -> None:
    assert main(["--version"]) == 0


def test_no_command_prints_help() -> None:
    assert main([]) == 1
