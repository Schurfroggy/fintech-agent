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

    monkeypatch.setattr(fr, "run_extraction", lambda market, **kw: FIXTURE)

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


def _market_workbook(path, market: str, *, currency: str, anomaly: int = 0) -> Path:
    """Minimal CN/JP workbook shaped like FinReporting's output."""
    import pandas as pd

    common = {
        "symbol": "TEST",
        "fiscal_year_end_date": "2025-12-31",
        "filing_date": "2026-03-01",
        "form_type": "annual report",
        "currency": currency,
        "anomaly_flag": anomaly,
        "anomaly_type": "imbalance" if anomaly else None,
        "anomaly_score": 0.9 if anomaly else None,
        "anomaly_detail": "assets != liabilities + equity" if anomaly else None,
    }
    is_row = {**common, "total_revenue": 1000.0, "cost_of_revenue": 600.0, "net_income": 120.0}
    bs_row = {**common, "total_assets": 5000.0, "total_liabilities": 3000.0, "total_shareholders_equity": 2000.0}
    cf_row = {**common, "net_cash_operating": 400.0, "net_cash_investing": -150.0, "net_cash_financing": -100.0}
    prefix = {"cn": "CN", "jp": "JP"}[market]
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame([is_row]).to_excel(writer, index=False, sheet_name=f"{prefix}_FIN_IS")
        pd.DataFrame([bs_row]).to_excel(writer, index=False, sheet_name=f"{prefix}_FIN_BS")
        pd.DataFrame([cf_row]).to_excel(writer, index=False, sheet_name=f"{prefix}_FIN_CF")
    return path


def test_cn_workbook_converts(tmp_path) -> None:
    from decimal import Decimal

    from finreader.adapters.finreporting import to_facts

    path = _market_workbook(tmp_path / "cn.xlsx", "cn", currency="CNY")
    facts, issues, doc = to_facts(path, market="cn", source_name="CN test")
    assert doc.currency_hint == "CNY"
    assert {f.statement for f in facts} == {
        StatementType.BALANCE_SHEET,
        StatementType.INCOME_STATEMENT,
        StatementType.CASH_FLOW_STATEMENT,
    }
    revenue = next(f for f in facts if f.canonical_name == "revenue")
    assert revenue.value == Decimal("1000.0")
    assert issues == []


def test_jp_workbook_converts_and_surfaces_anomaly(tmp_path) -> None:
    from finreader.adapters.finreporting import to_facts

    path = _market_workbook(tmp_path / "jp.xlsx", "jp", currency="JPY", anomaly=1)
    facts, issues, doc = to_facts(path, market="jp", source_name="JP test")
    assert doc.currency_hint == "JPY"
    assert facts
    assert any(i.code == "FINREPORTING_ANOMALY" for i in issues)


def test_symbol_keeps_leading_zeros(tmp_path) -> None:
    from finreader.adapters.finreporting import to_facts

    path = _market_workbook(tmp_path / "cn2.xlsx", "cn", currency="CNY")
    _facts, _issues, doc = to_facts(path, market="cn", source_name="CN", symbol="002415")
    assert doc.company_name == "002415"
