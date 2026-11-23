"""The Reader -> Auditor contract: schema shape, mock example, round-trip."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema

from finreader.export.json_export import load_result, result_json_schema
from finreader.models import SCHEMA_VERSION, ReaderResult

ROOT = Path(__file__).resolve().parents[1]
MOCK = ROOT / "schemas" / "mock_reader_result.json"


def test_schema_version_is_pinned() -> None:
    assert SCHEMA_VERSION == "reader.v1.0"


def test_mock_example_validates() -> None:
    instance = json.loads(MOCK.read_text())
    jsonschema.validate(instance=instance, schema=result_json_schema())
    assert instance["schema_version"] == SCHEMA_VERSION


def test_mock_round_trips_through_the_model() -> None:
    result = load_result(MOCK)
    again = json.loads(result.model_dump_json())
    assert again["run_id"] == result.run_id
    assert again["report"]["statements"][0]["facts"][0]["value"] == "120000000000"


def test_documented_fact_fields_exist() -> None:
    instance = json.loads(MOCK.read_text())
    fact = instance["report"]["statements"][0]["facts"][0]
    for key in (
        "canonical_name",
        "original_name",
        "value",
        "currency",
        "unit",
        "scale",
        "period_type",
        "period_end",
        "statement",
        "consolidation_scope",
        "source",
        "extraction_method",
        "mapping_method",
        "confidence",
        "review_required",
    ):
        assert key in fact, key
    assert isinstance(fact["value"], str)
    assert isinstance(fact["source"]["page"], int)
    assert "original_text" in fact["source"] or fact["evidence"][0]["original_text"]


def test_schema_exposes_value_status_tristate() -> None:
    schema = result_json_schema()
    defs = schema.get("$defs", {})
    value_status = json.dumps(defs.get("ValueStatus", {}))
    for token in ("present", "missing", "not_applicable"):
        assert token in value_status


def test_mock_contains_the_awkward_cases() -> None:
    instance = json.loads(MOCK.read_text())
    facts = [f for st in instance["report"]["statements"] for f in st["facts"]]
    statuses = {f["value_status"] for f in facts}
    assert {"present", "missing", "not_applicable"} <= statuses
    assert any(f["canonical_name"] is None for f in facts), "unmapped example"
    assert instance["review_queue"], "review example"
    assert instance["issues"], "issue example"


def test_result_type_is_stable() -> None:
    assert ReaderResult.model_fields["schema_version"].annotation is not None
