"""Offline regression cases for cash-balance period semantics.

Fixtures are synthetic workbooks, independent of the R00 reference answers.
"""

from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from finreader.adapters.finreporting import to_facts
from finreader.models import PeriodType, StatementType


@pytest.mark.parametrize("market,currency", [("cn", "CNY"), ("us", "USD"), ("jp", "JPY")])
@pytest.mark.parametrize(
    "fiscal_end,opening_date,flow_start",
    [
        ("2023-12-31", "2022-12-31", "2023-01-01"),
        ("2024-06-30", "2023-06-30", "2023-07-01"),
    ],
)
def test_cash_balances_have_instant_dates_and_flows_remain_annual(
    tmp_path, market, currency, fiscal_end, opening_date, flow_start
):
    metadata = {
        "symbol": "PERIOD_FIXTURE",
        "fiscal_year_end_date": fiscal_end,
        "filing_date": "2025-01-31",
        "form_type": "annual report",
        "currency": currency,
        "reported_unit": "人民币元" if market == "cn" else currency,
        "unit_scale": 1,
    }
    rows = {
        "IS": {**metadata, "total_revenue": "250.75", "net_income": "35.25"},
        "BS": {**metadata, "total_assets": "500.50"},
        "CF": {
            **metadata,
            "cash_beginning_of_period": "100.25",
            "cash_end_of_period": "135.50",
            "net_cash_operating": "50.25",
            "net_cash_investing": "-10.50",
            "net_cash_financing": "-4.50",
            "net_change_in_cash": "35.25",
        },
    }
    path = tmp_path / f"{market}-periods.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for statement, values in rows.items():
            pd.DataFrame([values]).to_excel(
                writer, index=False, sheet_name=f"{market.upper()}_FIN_{statement}"
            )

    facts, issues, document = to_facts(path, market=market, source_name="period fixture")
    assert issues == []
    assert document.period_end == date.fromisoformat(fiscal_end)
    assert len(facts) == 9
    for fact in facts:
        expected_end = date.fromisoformat(fiscal_end)
        if fact.canonical_name == "cash_beginning_of_period":
            expected_type, expected_start = PeriodType.INSTANT, None
            expected_end = date.fromisoformat(opening_date)
        elif fact.canonical_name == "cash_end_of_period" or fact.statement is StatementType.BALANCE_SHEET:
            expected_type, expected_start = PeriodType.INSTANT, None
        else:
            expected_type = PeriodType.DURATION
            expected_start = date.fromisoformat(flow_start)
        assert fact.period_type is expected_type, fact.canonical_name
        assert fact.period_start == expected_start, fact.canonical_name
        assert fact.period_end == expected_end, fact.canonical_name
        assert fact.period_label == (f"FY{fiscal_end[:4]}" if expected_start else expected_end.isoformat())
        assert fact.fiscal_year == int(fiscal_end[:4])
        assert fact.evidence[0].xbrl.period_start == expected_start
        assert fact.evidence[0].xbrl.period_end == expected_end

    by_name = {fact.canonical_name: fact for fact in facts}
    assert by_name["cash_beginning_of_period"].value == Decimal("100.25")
    assert by_name["cash_end_of_period"].value == Decimal("135.50")
    assert by_name["net_cash_from_operating_activities"].value == Decimal("50.25")
    assert by_name["net_cash_from_investing_activities"].value == Decimal("-10.50")
