"""Statement locating on the sample PDF (deterministic path only)."""

from __future__ import annotations

from datetime import date

from finreader.documents.pdf import load_meta, parse_pdf
from finreader.extraction.statements import build_blocks, find_titles
from finreader.models import ConsolidationScope, PeriodType, StatementType


def _blocks(sample_pdf, **kwargs):
    meta = load_meta(sample_pdf)
    parsed = parse_pdf(sample_pdf, meta, **kwargs)
    return build_blocks(parsed)


def test_all_three_statements_found(sample_pdf) -> None:
    blocks = _blocks(sample_pdf)
    assert {b.statement for b in blocks} == {
        StatementType.BALANCE_SHEET,
        StatementType.INCOME_STATEMENT,
        StatementType.CASH_FLOW_STATEMENT,
    }


def test_title_hits_are_on_expected_pages(sample_pdf) -> None:
    meta = load_meta(sample_pdf)
    parsed = parse_pdf(sample_pdf, meta)
    pages = {h.statement: h.page for h in find_titles(parsed)}
    assert pages[StatementType.BALANCE_SHEET] == 2
    assert pages[StatementType.INCOME_STATEMENT] == 3
    assert pages[StatementType.CASH_FLOW_STATEMENT] == 4


def test_balance_sheet_header_metadata(sample_pdf) -> None:
    bs = next(b for b in _blocks(sample_pdf) if b.statement is StatementType.BALANCE_SHEET)
    assert bs.scale == 1_000_000
    assert bs.currency == "USD"
    assert bs.scope is ConsolidationScope.CONSOLIDATED
    assert [p.period_end for p in bs.periods] == [date(2025, 12, 31), date(2024, 12, 31)]
    assert all(p.period_type is PeriodType.INSTANT for p in bs.periods)
    assert bs.periods[0].is_primary


def test_income_statement_uses_duration_periods(sample_pdf) -> None:
    inc = next(b for b in _blocks(sample_pdf) if b.statement is StatementType.INCOME_STATEMENT)
    assert all(p.period_type is PeriodType.DURATION for p in inc.periods)
    assert inc.periods[0].period_start == date(2025, 1, 1)


def test_columns_are_assigned_per_period(sample_pdf) -> None:
    bs = next(b for b in _blocks(sample_pdf) if b.statement is StatementType.BALANCE_SHEET)
    data_rows = [r for r in bs.rows if r.amounts and len(r.amounts) == 2]
    assert len(data_rows) >= 15
    for row in data_rows:
        assert {a.column_index for a in row.amounts} == {0, 1}


def test_fixture_is_not_scanned(sample_pdf) -> None:
    meta = load_meta(sample_pdf)
    assert meta.is_scanned is False
    assert meta.company_name and "ACME" in meta.company_name
    assert meta.period_end == date(2025, 12, 31)
