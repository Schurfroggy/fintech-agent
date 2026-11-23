"""XBRL instance parsing: facts, contexts, units, dimensions, dei metadata."""

from __future__ import annotations

from datetime import date

from finreader.documents.xbrl import classify_xbrl_concept, detect_format, parse_xbrl
from finreader.models import DocumentFormat, PeriodType, StatementType


def test_detects_instance_document(sample_xbrl) -> None:
    assert detect_format(sample_xbrl) is DocumentFormat.XBRL_INSTANCE


def test_facts_and_contexts(sample_xbrl) -> None:
    parsed = parse_xbrl(sample_xbrl)
    assert len(parsed.xbrl_facts) > 15
    assets = [f for f in parsed.xbrl_facts if f.concept == "us-gaap:Assets"]
    assert len(assets) == 2
    assert {f.period_end for f in assets} == {date(2025, 12, 31), date(2024, 12, 31)}
    assert all(f.period_type is PeriodType.INSTANT for f in assets)
    assert assets[0].decimals == -6
    assert assets[0].context_ref.startswith("c-")


def test_units_are_parsed(sample_xbrl) -> None:
    parsed = parse_xbrl(sample_xbrl)
    assert parsed.xbrl_units["usd"] == "iso4217:USD"
    assert "/" in parsed.xbrl_units["usdPerShare"]
    assert "shares" in parsed.xbrl_units["shares"]


def test_dei_metadata(sample_xbrl) -> None:
    meta = parse_xbrl(sample_xbrl).meta
    assert meta.company_name == "ACME INDUSTRIES, INC."
    assert meta.period_end == date(2025, 12, 31)
    assert meta.form_type == "10-K"
    assert meta.ticker == "ACME"


def test_values_are_exact_decimals(sample_xbrl) -> None:
    parsed = parse_xbrl(sample_xbrl)
    revenue = next(f for f in parsed.xbrl_facts if f.concept.endswith("RevenueFromContractWithCustomerExcludingAssessedTax"))
    assert str(revenue.value) == "120000000000"
    eps = next(f for f in parsed.xbrl_facts if f.concept.endswith("EarningsPerShareBasic"))
    assert str(eps.value) == "2.35"


def test_concept_classification() -> None:
    assert classify_xbrl_concept("us-gaap:Assets")[0] is StatementType.BALANCE_SHEET
    assert classify_xbrl_concept("us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax")[0] is StatementType.INCOME_STATEMENT
    assert classify_xbrl_concept("us-gaap:NetCashProvidedByUsedInOperatingActivities")[0] is StatementType.CASH_FLOW_STATEMENT
    assert classify_xbrl_concept("ex:CustomThing")[0] is StatementType.UNKNOWN
