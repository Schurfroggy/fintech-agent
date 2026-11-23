"""LLM layer: narrow interface, defensive parsing, hard budget."""

from __future__ import annotations

import pytest

from finreader.config import Settings
from finreader.llm.client import DeepSeekLLMClient, LLMBudgetExceeded, LLMUnavailable, NullLLMClient, _parse_json_payload
from finreader.llm.prompts import MappingAnswer, make_llm_mapper
from finreader.models import StatementType


def test_parse_json_payload_plain() -> None:
    answer = _parse_json_payload('{"canonical_name": "total_assets", "confidence": 0.9, "reason": "x"}', MappingAnswer)
    assert answer is not None and answer.canonical_name == "total_assets"


def test_parse_json_payload_with_fences_and_prose() -> None:
    text = 'Here you go:\n```json\n{"canonical_name": null, "confidence": 0, "reason": "no fit"}\n```'
    answer = _parse_json_payload(text, MappingAnswer)
    assert answer is not None and answer.canonical_name is None


def test_parse_json_payload_rejects_garbage() -> None:
    assert _parse_json_payload("not json at all", MappingAnswer) is None
    assert _parse_json_payload('{"confidence": "high"}', MappingAnswer) is None


def test_null_client_is_disabled() -> None:
    client = NullLLMClient()
    assert client.enabled is False
    answer, usage = client.complete_json("s", "u", MappingAnswer)
    assert answer is None and usage.calls == 0


def test_disabled_client_raises_on_use() -> None:
    settings = Settings(use_llm="off", _env_file=None)
    client = DeepSeekLLMClient(settings)
    with pytest.raises(LLMUnavailable):
        client.complete_json("s", "u", MappingAnswer)


def test_no_api_key_means_disabled(monkeypatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    settings = Settings(use_llm="auto", _env_file=None)
    assert settings.llm_enabled() is False


def test_budget_flag() -> None:
    settings = Settings(use_llm="on", deepseek_api_key="sk-test", llm_max_calls_per_run=1, _env_file=None)
    client = DeepSeekLLMClient(settings)
    client.calls = 1
    with pytest.raises(LLMBudgetExceeded):
        client.complete_json("s", "u", MappingAnswer)


def test_llm_mapper_rejects_out_of_list_concepts() -> None:
    class Fake:
        enabled = True

        def complete_json(self, system, user, schema, *, purpose="unknown"):
            return MappingAnswer(canonical_name="made_up_concept", confidence=0.99, reason="hallucinated"), None

    mapper = make_llm_mapper(Fake())
    name, confidence, reason = mapper("something", StatementType.BALANCE_SHEET, [("total_assets", "Total assets")])
    assert name is None
    assert "out-of-list" in reason


def test_llm_mapper_accepts_in_list_concepts() -> None:
    class Fake:
        enabled = True

        def complete_json(self, system, user, schema, *, purpose="unknown"):
            return MappingAnswer(canonical_name="total_assets", confidence=0.8, reason="match"), None

    mapper = make_llm_mapper(Fake())
    name, confidence, _ = mapper("something", StatementType.BALANCE_SHEET, [("total_assets", "Total assets")])
    assert name == "total_assets"
    assert confidence == 0.8
