"""End-to-end graph behaviour on the sample filings."""

from __future__ import annotations

import json
from decimal import Decimal

import jsonschema

from finreader.export.json_export import result_json_schema
from finreader.graph import RunOptions, run_reader
from finreader.models import ExtractionMethod, RunStatus, ValueStatus


def _run(path, **option_kwargs):
    out = option_kwargs.pop("output_path", None)
    state = run_reader(
        path,
        options=RunOptions(output_path=out, **option_kwargs),
        checkpointer="none",
    )
    return state, state["result"]


def test_pdf_pipeline_end_to_end(sample_pdf) -> None:
    state, result = _run(sample_pdf)
    assert result is not None
    assert result.status is RunStatus.SUCCESS
    assert result.report.document.company_name and "ACME" in result.report.document.company_name
    statements = {s.statement.value: s for s in result.report.statements}
    assert set(statements) == {"balance_sheet", "income_statement", "cash_flow_statement"}
    assert len(result.report.all_facts) == 92
    assert result.metrics.facts_unmapped == 0


def test_every_fact_has_locatable_evidence(sample_pdf) -> None:
    _, result = _run(sample_pdf)
    for fact in result.report.all_facts:
        assert fact.evidence, fact.fact_id
        assert fact.evidence[0].original_text.strip()
        assert fact.source.page and fact.source.page >= 1
        assert fact.evidence[0].extraction_method in {
            ExtractionMethod.PDF_TEXT_ROW,
            ExtractionMethod.PDF_TABLE,
        }


def test_values_are_exact_decimals_not_floats(sample_pdf) -> None:
    _, result = _run(sample_pdf)
    bs = next(s for s in result.report.statements if s.statement.value == "balance_sheet")
    total_assets = next(f for f in bs.facts if f.canonical_name == "total_assets" and not f.is_comparative)
    assert total_assets.value == Decimal("110000000000")
    assert total_assets.scale == 1_000_000
    payload = json.loads(total_assets.model_dump_json())
    assert payload["value"] == "110000000000"


def test_not_applicable_is_preserved(sample_pdf) -> None:
    _, result = _run(sample_pdf)
    na = [f for f in result.report.all_facts if f.value_status is ValueStatus.NOT_APPLICABLE]
    assert na and na[0].original_name == "Repayments of long-term debt"
    assert na[0].value is None


def test_output_json_matches_schema(sample_pdf, tmp_path) -> None:
    out = tmp_path / "result.json"
    _, result = _run(sample_pdf, output_path=str(out))
    assert out.exists()
    instance = json.loads(out.read_text())
    jsonschema.validate(instance=instance, schema=result_json_schema())


def test_xbrl_pipeline_end_to_end(sample_xbrl) -> None:
    _, result = _run(sample_xbrl)
    assert result.status is RunStatus.SUCCESS
    assert result.report.xbrl_taxonomy == "us-gaap"
    facts = result.report.all_facts
    assert facts and all(f.evidence[0].xbrl is not None for f in facts)
    revenue = next(f for f in facts if f.canonical_name == "revenue")
    assert revenue.value == Decimal("120000000000")
    assert revenue.currency == "USD"


def test_runs_are_deterministic(sample_pdf) -> None:
    _, first = _run(sample_pdf)
    _, second = _run(sample_pdf)
    a = [(f.fact_id, str(f.value)) for f in first.report.all_facts]
    b = [(f.fact_id, str(f.value)) for f in second.report.all_facts]
    assert a == b


def test_node_logs_are_recorded(sample_pdf) -> None:
    _, result = _run(sample_pdf)
    nodes = [log.node for log in result.pipeline.nodes]
    for expected in ("load_document", "parse_document", "classify_statements", "extract_facts", "map_concepts", "validate_extraction", "export_result"):
        assert expected in nodes
    assert result.metrics.total_duration_ms > 0


def test_value_equals_raw_times_scale(sample_pdf, sample_xbrl) -> None:
    """The arithmetic contract every consumer relies on."""
    for path in (sample_pdf, sample_xbrl):
        _, result = _run(path)
        for fact in result.report.all_facts:
            if fact.value is None:
                continue
            assert fact.raw_value is not None
            assert fact.value == fact.raw_value * fact.scale, fact.fact_id
