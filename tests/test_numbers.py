"""Amount / unit / date parsing — the foundation of trustworthy extraction."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from finreader.extraction.numbers import (
    detect_currency,
    detect_scale,
    looks_like_amount,
    parse_amount,
    parse_dates,
    parse_years,
    scale_value,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,234", Decimal("1234")),
        ("1,234.56", Decimal("1234.56")),
        ("(1,234)", Decimal("-1234")),
        ("(0.5)", Decimal("-0.5")),
        ("0", Decimal("0")),
        ("$1,234", Decimal("1234")),
        ("12.5%", Decimal("12.5")),
        ("\u22121,000", Decimal("-1000")),
    ],
)
def test_parse_amount_values(text: str, expected: Decimal) -> None:
    parsed = parse_amount(text)
    assert parsed.ok
    assert parsed.value == expected


def test_zero_is_not_missing() -> None:
    zero = parse_amount("0")
    missing = parse_amount("")
    dash = parse_amount("\u2014")
    assert zero.ok and zero.value == Decimal("0") and not zero.is_not_applicable
    assert not missing.ok and missing.value is None
    assert dash.ok and dash.is_not_applicable and dash.value is None


@pytest.mark.parametrize("token", ["-", "\u2014", "n/a", "N/A", "*", "nil"])
def test_dash_tokens_are_not_applicable(token: str) -> None:
    parsed = parse_amount(token)
    assert parsed.ok
    assert parsed.is_not_applicable
    assert parsed.value is None


def test_garbage_is_rejected() -> None:
    parsed = parse_amount("see note 5")
    assert not parsed.ok
    assert looks_like_amount("see note 5") is False


def test_looks_like_amount() -> None:
    assert looks_like_amount("(1,234)")
    assert looks_like_amount("\u2014")
    assert looks_like_amount("0")
    assert not looks_like_amount("Cash")


def test_detect_scale() -> None:
    assert detect_scale("($ in millions, except per share data)") == 1_000_000
    assert detect_scale("In thousands") == 1_000
    assert detect_scale("") is None


def test_detect_currency() -> None:
    assert detect_currency("($ in millions)") == "USD"
    assert detect_currency("\u00a5 in millions") == "CNY"
    assert detect_currency("no symbol") is None


def test_dates_and_years() -> None:
    assert parse_dates("For the fiscal year ended December 31, 2025") == [date(2025, 12, 31)]
    assert parse_dates("December 31, 2025 2024") == [date(2025, 12, 31)]
    assert [y for _, y in parse_years("December 31, 2025 2024")] == [2025, 2024]


def test_scale_value_keeps_precision() -> None:
    assert scale_value(Decimal("2.35"), 1) == Decimal("2.35")
    assert scale_value(Decimal("120000"), 1_000_000) == Decimal("120000000000")
    assert scale_value(None, 1000) is None
