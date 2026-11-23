"""Canonical mapping: precedence, statement scoping, abstention."""

from __future__ import annotations

import pytest

from finreader.mapping import CanonicalMapper, load_taxonomy
from finreader.models import MappingMethod, StatementType


@pytest.fixture(scope="module")
def mapper() -> CanonicalMapper:
    return CanonicalMapper(taxonomy=load_taxonomy())


def test_taxonomy_is_consistent() -> None:
    tax = load_taxonomy()
    names = [c.name for c in tax.concepts]
    assert len(names) == len(set(names))
    for statement in StatementType:
        if statement is StatementType.UNKNOWN:
            continue
        assert tax.by_statement(statement)


@pytest.mark.parametrize(
    ("label", "statement", "expected"),
    [
        ("Total assets", StatementType.BALANCE_SHEET, "total_assets"),
        ("Total liabilities", StatementType.BALANCE_SHEET, "total_liabilities"),
        ("Total liabilities and stockholders' equity", StatementType.BALANCE_SHEET, "total_liabilities_and_equity"),
        ("Total current liabilities", StatementType.BALANCE_SHEET, "total_current_liabilities"),
        ("Total stockholders' equity", StatementType.BALANCE_SHEET, "total_equity"),
        ("Net revenues", StatementType.INCOME_STATEMENT, "revenue"),
        ("Cost of revenues", StatementType.INCOME_STATEMENT, "cost_of_revenue"),
        ("Net income", StatementType.INCOME_STATEMENT, "net_income"),
        ("Net income", StatementType.CASH_FLOW_STATEMENT, "cash_flow_net_income"),
        ("Net income attributable to parent", StatementType.INCOME_STATEMENT, "net_income_attributable_to_parent"),
        ("Net cash provided by operating activities", StatementType.CASH_FLOW_STATEMENT, "net_cash_from_operating_activities"),
        ("Cash and cash equivalents at beginning of period", StatementType.CASH_FLOW_STATEMENT, "cash_beginning_of_period"),
        ("Cash and cash equivalents at end of period", StatementType.CASH_FLOW_STATEMENT, "cash_end_of_period"),
        ("Basic earnings per share", StatementType.INCOME_STATEMENT, "earnings_per_share_basic"),
    ],
)
def test_label_mapping(mapper: CanonicalMapper, label: str, statement: StatementType, expected: str) -> None:
    decision = mapper.map_label(label, statement)
    assert decision.canonical_name == expected, decision.rationale


def test_statement_scoping_prevents_cross_statement_confusion(mapper: CanonicalMapper) -> None:
    bs = mapper.map_label("Net income", StatementType.BALANCE_SHEET)
    assert bs.canonical_name is None


def test_unknown_label_abstains(mapper: CanonicalMapper) -> None:
    decision = mapper.map_label("Commitments and contingencies", StatementType.BALANCE_SHEET)
    assert decision.canonical_name is None
    assert decision.method is MappingMethod.UNMAPPED


def test_xbrl_concept_mapping(mapper: CanonicalMapper) -> None:
    decision = mapper.map_xbrl("us-gaap:Assets", StatementType.UNKNOWN)
    assert decision.canonical_name == "total_assets"
    assert decision.method is MappingMethod.XBRL_CONCEPT
    assert decision.confidence == 1.0


def test_xbrl_concept_reused_across_statements_is_resolved_by_statement(mapper: CanonicalMapper) -> None:
    in_is = mapper.map_xbrl("us-gaap:NetIncomeLoss", StatementType.INCOME_STATEMENT)
    in_cf = mapper.map_xbrl("us-gaap:NetIncomeLoss", StatementType.CASH_FLOW_STATEMENT)
    assert in_is.canonical_name == "net_income"
    assert in_cf.canonical_name == "cash_flow_net_income"


def test_xbrl_unknown_concept(mapper: CanonicalMapper) -> None:
    decision = mapper.map_xbrl("us-gaap:SomeMadeUpConcept", StatementType.BALANCE_SHEET)
    assert decision.canonical_name is None


def test_fuzzy_match_requires_token_overlap(mapper: CanonicalMapper) -> None:
    # Same statement, similar wording, different meaning.
    decision = mapper.map_label("Cash and cash equivalents at beginning of year", StatementType.CASH_FLOW_STATEMENT)
    assert decision.canonical_name == "cash_beginning_of_period"


def test_llm_mapper_is_only_consulted_after_rules_fail() -> None:
    calls: list[str] = []

    def fake_llm(label, statement, candidates):
        calls.append(label)
        return candidates[0][0] if candidates else None, 0.8, "fake"

    mapper = CanonicalMapper(taxonomy=load_taxonomy(), llm_mapper=fake_llm)
    mapper.map_label("Total assets", StatementType.BALANCE_SHEET)
    assert calls == []
    decision = mapper.map_label("Zzzz qqqq", StatementType.BALANCE_SHEET)
    assert decision.method is MappingMethod.LLM
    assert calls == ["Zzzz qqqq"]
