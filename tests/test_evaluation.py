"""Evaluation harness wiring (runs the reader on the labelled sample set)."""

from __future__ import annotations

from pathlib import Path

from finreader.config import Settings
from finreader.evaluation.runner import run_evaluation

ROOT = Path(__file__).resolve().parents[1]


def test_evaluation_reports_metrics(tmp_path) -> None:
    report = run_evaluation(
        ROOT / "data" / "eval",
        out_path=tmp_path / "eval.json",
        settings=Settings(use_llm="off", _env_file=None),
        limit=1,
    )
    summary = report["summary"]
    assert summary["documents_evaluated"] == 1
    assert summary["statement_detection_accuracy"] == 1.0
    assert summary["fact_f1"] > 0.9
    assert summary["value_exact_match_rate"] == 1.0
    assert summary["schema_compliance_rate"] == 1.0
    assert (tmp_path / "eval.json").exists()


def test_metrics_are_per_case_not_global() -> None:
    report = run_evaluation(
        ROOT / "data" / "eval",
        settings=Settings(use_llm="off", _env_file=None),
        limit=2,
    )
    assert len(report["cases"]) == 2
    ids = {case["case_id"] for case in report["cases"]}
    assert ids == {"acme_10k_2025_pdf", "acme_2025_xbrl"}
