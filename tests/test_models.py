"""Schema invariants: the contract must be impossible to violate silently."""

from __future__ import annotations

import json
from datetime import date

import pytest
from pydantic import ValidationError

from finreader.models import (
    Evidence,
    ExtractionMethod,
    FinancialFact,
    MappingMethod,
    PeriodType,
    SourceLocation,
    StatementType,
    ValueStatus,
)


def make_fact(**overrides) -> FinancialFact:
    evidence = Evidence(
        evidence_id="E1",
        location=SourceLocation(file="a.pdf", page=1),
        original_text="Total assets 100",
        parser="test",
        extraction_method=ExtractionMethod.PDF_TEXT_ROW,
    )
    data = dict(
        fact_id="F1",
        statement=StatementType.BALANCE_SHEET,
        canonical_name="total_assets",
        original_name="Total assets",
        value="100.00",
        raw_value_text="100",
        raw_value="100",
        value_status=ValueStatus.PRESENT,
        period_type=PeriodType.INSTANT,
        period_end=date(2025, 12, 31),
        source=evidence.location,
        evidence=[evidence],
        extraction_method=ExtractionMethod.PDF_TEXT_ROW,
        mapping_method=MappingMethod.EXACT_LABEL,
    )
    data.update(overrides)
    return FinancialFact(**data)


def test_decimal_is_serialized_as_string() -> None:
    payload = json.loads(make_fact().model_dump_json())
    assert payload["value"] == "100.00"
    assert isinstance(payload["value"], str)


def test_present_requires_value() -> None:
    with pytest.raises(ValidationError):
        make_fact(value=None)


def test_missing_value_may_still_have_a_canonical_name() -> None:
    """We can know *which* line item it is and still be unable to read its amount."""
    fact = make_fact(value=None, raw_value=None, value_status=ValueStatus.MISSING)
    assert fact.value is None
    assert fact.canonical_name == "total_assets"


def test_missing_value_is_allowed_without_canonical() -> None:
    fact = make_fact(
        value=None,
        raw_value=None,
        value_status=ValueStatus.MISSING,
        canonical_name=None,
        mapping_method=MappingMethod.UNMAPPED,
        mapping_confidence=0.0,
    )
    assert fact.value is None


def test_unmapped_fact_cannot_claim_a_method() -> None:
    with pytest.raises(ValidationError):
        make_fact(canonical_name=None, mapping_method=MappingMethod.EXACT_LABEL)


def test_evidence_is_mandatory() -> None:
    with pytest.raises(ValidationError):
        make_fact(evidence=[])


def test_extra_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        make_fact(unexpected_field=1)


def test_reported_zero_differs_from_missing() -> None:
    zero = make_fact(value="0", raw_value="0")
    missing = make_fact(
        value=None,
        raw_value=None,
        value_status=ValueStatus.MISSING,
        canonical_name=None,
        mapping_method=MappingMethod.UNMAPPED,
        mapping_confidence=0.0,
    )
    assert zero.value == 0
    assert missing.value is None
    assert zero.value_status is not missing.value_status
