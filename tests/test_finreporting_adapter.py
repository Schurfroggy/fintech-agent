"""Adapter for the vendored FinReporting US extractor (offline, fixture-based)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from finreader.adapters.finreporting import FIELD_MAP, to_facts
from finreader.concepts import load_taxonomy
from finreader.models import DocumentFormat, StatementType

FIXTURE = Path(__file__).resolve().parents[1] / "data" / "fixtures" / "finreporting" / "AAPL_3statements.xlsx"


@pytest.fixture(scope="module")
def converted():
    return to_facts(FIXTURE, source_name="AAPL 10-K (FinReporting)")


def test_workbook_is_convertible(converted) -> None:
    facts, issues, doc = converted
    assert doc.format is DocumentFormat.FINREPORTING
    assert doc.company_name == "AAPL"
    assert doc.period_end.isoformat() == "2026-09-26"
    assert len(facts) == 43
    assert issues == []


def test_all_three_statements_present(converted) -> None:
    facts, _issues, _doc = converted
    found = {f.statement for f in facts}
    assert found == {
        StatementType.BALANCE_SHEET,
        StatementType.INCOME_STATEMENT,
        StatementType.CASH_FLOW_STATEMENT,
    }


def test_every_fact_maps_to_a_real_canonical_concept(converted) -> None:
    facts, _issues, _doc = converted
    taxonomy = load_taxonomy()
    for fact in facts:
        assert fact.canonical_name in FIELD_MAP.values()
        assert taxonomy.get(fact.canonical_name) is not None, fact.canonical_name


def test_headline_values_match_the_filing(converted) -> None:
    facts, _issues, _doc = converted
    by_name = {f.original_name: f for f in facts}
    assert by_name["total_assets"].value == Decimal("404548000000")
    assert by_name["total_revenue"].value == Decimal("478834000000")
    assert by_name["net_cash_operating"].value == Decimal("145097000000")


def test_evidence_carries_the_xbrl_tag(converted) -> None:
    facts, _issues, _doc = converted
    for fact in facts:
        evidence = fact.evidence[0]
        assert evidence.xbrl is not None
        assert evidence.parser.startswith("finreporting")
        assert evidence.original_text


def test_period_types_follow_the_statement(converted) -> None:
    facts, _issues, _doc = converted
    bs = [f for f in facts if f.statement is StatementType.BALANCE_SHEET][0]
    cf = [f for f in facts if f.statement is StatementType.CASH_FLOW_STATEMENT][0]
    assert bs.period_type.value == "instant"
    assert cf.period_type.value == "duration"
    assert cf.period_start is not None


def test_new_canonical_concepts_exist() -> None:
    taxonomy = load_taxonomy()
    for name in ("marketable_securities_noncurrent", "other_noncurrent_liabilities", "noncontrolling_interests"):
        assert taxonomy.get(name) is not None


def test_extraction_runs_through_the_graph(monkeypatch) -> None:
    """The pipeline is a graph (load -> validate -> export), not a side door."""
    import finreader.adapters.finreporting as fr
    from finreader.config import Settings
    from finreader.graph import RunOptions, run_reader
    from finreader.models import RunStatus

    monkeypatch.setattr(fr, "resolve_cik", lambda symbol: "0000320193")
    monkeypatch.setattr(fr, "run_us_extraction", lambda symbol, cik, workdir, **kw: FIXTURE)

    state = run_reader(
        "AAPL",
        options=RunOptions(symbol="AAPL"),
        settings=Settings(use_llm="off", _env_file=None),
    )
    result = state["result"]
    assert result.status is RunStatus.SUCCESS
    assert len(result.report.all_facts) == 43
    nodes = [log.node for log in result.pipeline.nodes]
    assert nodes == ["load_finreporting", "validate", "export_result"]
    assert result.report.document.format.value == "finreporting"
    assert result.metrics.coverage["balance_sheet"] == 1.0
