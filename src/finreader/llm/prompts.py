"""Prompts + typed responses for the two narrow LLM jobs in the Reader.

The LLM is allowed to do exactly two things:
  1. pick a canonical concept from a closed list (or answer null),
  2. pick a statement type for an unlabelled table (or answer null).
It is never asked to read or compute numbers.
"""

from __future__ import annotations

from typing import Callable

from pydantic import BaseModel, Field

from ..models import MappingMethod, StatementType
from .client import LLMClientProtocol

MAPPING_SYSTEM = """\
You are a financial-statement taxonomy adjudicator.

You receive one line item label from a financial statement and a CLOSED list of
canonical concepts. Choose the single concept that means exactly the same thing.

Hard rules:
- If the label reports a different level of aggregation, a different period, or a
  different meaning than every candidate, answer canonical_name=null.
- Never invent a concept id. Use only ids from the candidate list.
- "Total X", "X, net", and "X" are different concepts when the candidates make
  that distinction.
- Lower confidence when the label is truncated, ambiguous, or has footnote noise.

Reply with a single JSON object and nothing else:
{"canonical_name": "<id from candidates>" | null, "confidence": 0.0-1.0, "reason": "<short>"}
"""

CLASSIFY_SYSTEM = """\
You classify a table extracted from a financial report into exactly one of:
balance_sheet, income_statement, cash_flow_statement, unknown.

Judge only from the printed title and the first rows. If the evidence is not
sufficient, answer "unknown". Reply with one JSON object:
{"statement": "balance_sheet|income_statement|cash_flow_statement|unknown", "confidence": 0.0-1.0, "reason": "<short>"}
"""


class MappingAnswer(BaseModel):
    canonical_name: str | None = Field(default=None)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = Field(default="")


class ClassifyAnswer(BaseModel):
    statement: str = Field(default="unknown")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = Field(default="")


def mapping_user_prompt(label: str, statement: StatementType, candidates: list[tuple[str, str]]) -> str:
    lines = [f"label: {label!r}", f"statement: {statement.value}", "candidates:"]
    for cid, lab in candidates:
        lines.append(f"  - {cid}: {lab}")
    return "\n".join(lines)


def make_llm_mapper(
    client: LLMClientProtocol,
) -> Callable[[str, StatementType, list[tuple[str, str]]], tuple[str | None, float, str]]:
    def _map(label: str, statement: StatementType, candidates: list[tuple[str, str]]):
        answer, _usage = client.complete_json(
            MAPPING_SYSTEM,
            mapping_user_prompt(label, statement, candidates),
            MappingAnswer,
            purpose="mapping",
        )
        if answer is None:
            return None, 0.0, "llm returned unparseable output"
        allowed = {cid for cid, _ in candidates}
        if answer.canonical_name is None:
            return None, 0.0, f"llm abstained: {answer.reason}"
        if answer.canonical_name not in allowed:
            return None, 0.0, f"llm returned out-of-list concept {answer.canonical_name!r}"
        return answer.canonical_name, answer.confidence, answer.reason

    return _map


def classify_statement_with_llm(
    client: LLMClientProtocol,
    title: str,
    sample_lines: list[str],
) -> tuple[StatementType | None, float, str]:
    prompt = f"title: {title!r}\nfirst rows:\n" + "\n".join(f"  {line}" for line in sample_lines[:10])
    answer, _usage = client.complete_json(CLASSIFY_SYSTEM, prompt, ClassifyAnswer, purpose="classification")
    if answer is None:
        return None, 0.0, "llm returned unparseable output"
    try:
        statement = StatementType(answer.statement)
    except ValueError:
        return None, 0.0, f"invalid statement {answer.statement!r}"
    if statement is StatementType.UNKNOWN:
        return None, answer.confidence, answer.reason
    return statement, answer.confidence, answer.reason


__all__ = [
    "ANSWER_SYSTEM",
    "AnswerModel",
    "CLASSIFY_SYSTEM",
    "MAPPING_SYSTEM",
    "ClassifyAnswer",
    "MappingAnswer",
    "ROUTE_SYSTEM",
    "RouteModel",
    "answer_user_prompt",
    "classify_statement_with_llm",
    "make_llm_mapper",
    "mapping_user_prompt",
    "MappingMethod",
]

ANSWER_SYSTEM = """\
You answer questions about a financial report that has already been parsed into facts.

Hard rules:
- Use ONLY the facts listed in the input. Never compute, estimate, or recall numbers.
- If the facts do not contain the answer, say so explicitly and name what is missing.
- Cite the fact ids you used (e.g. F3a9c1e0b2d4). Quote values exactly as given.

Reply with one JSON object:
{"answer": "<one short paragraph>", "fact_ids": ["<id>", ...]}
"""


class AnswerModel(BaseModel):
    answer: str = Field(default="")
    fact_ids: list[str] = Field(default_factory=list)


def answer_user_prompt(question: str, facts: list[dict]) -> str:
    import json as _json

    body = _json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
    return f"question: {question}\nfacts: {body}"

ROUTE_SYSTEM = """\
You translate a user's request into ONE command from a fixed list for a
financial-report inspection shell. You never answer the question yourself.

Allowed commands:
  statements                      — list the three statements
  show <bs|is|cf> [period]        — print the facts of one statement
  fact <fact_id|label>            — show one fact with evidence
  search <text>                   — find facts by label
  issues [error|warning|info]     — list extraction issues
  review                         — list open human-review items
  status                         — current run summary
  export [path]                  — write the result JSON

If the request cannot be served by these commands (e.g. it asks for an audit
opinion, or for data that is not in the extracted facts), answer command="none".

Reply with one JSON object:
{"command": "<one of the commands>", "args": "<arguments, may be empty>", "confidence": 0.0-1.0, "why": "<short>"}
"""


class RouteModel(BaseModel):
    command: str = Field(default="none")
    args: str = Field(default="")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    why: str = Field(default="")
