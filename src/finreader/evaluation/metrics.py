"""Reader-specific metrics.

Deliberately *not* "did the audit conclusion come out right": the Reader is scored
on whether it read the document and represented it faithfully.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from ..export.json_export import result_json_schema
from ..mapping.taxonomy import normalize_label
from ..models import FinancialFact, ReaderResult, ValueStatus


def _dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def fact_key(fact: FinancialFact, *, use_canonical: bool = True) -> tuple[str, str, str]:
    name = (fact.canonical_name or "") if use_canonical else ""
    if not name:
        name = "raw:" + normalize_label(fact.original_name)
    return (fact.statement.value, fact.period_end.isoformat(), name)


def expected_key(item: dict) -> tuple[str, str, str]:
    name = item.get("canonical_name") or ""
    if not name:
        name = "raw:" + normalize_label(item.get("original_name", ""))
    return (item["statement"], str(item["period_end"]), name)


@dataclass
class CaseScore:
    case_id: str
    file: str
    ok: bool
    statements_expected: int = 3
    statements_found: int = 0
    statements_correct: int = 0
    truth_facts: int = 0
    pred_facts: int = 0
    true_positives: int = 0
    value_matches: int = 0
    mapping_matches: int = 0
    period_matches: int = 0
    unit_matches: int = 0
    evidence_matches: int = 0
    schema_compliant: bool = False
    schema_errors: list[str] = field(default_factory=list)
    missing_keys: list[str] = field(default_factory=list)
    extra_keys: list[str] = field(default_factory=list)
    value_mismatches: list[str] = field(default_factory=list)
    mapping_mismatches: list[str] = field(default_factory=list)
    review_expected: int = 0
    review_caught: int = 0
    review_false_alarms: int = 0
    duration_s: float = 0.0
    llm_cost_usd: float = 0.0
    llm_calls: int = 0
    status: str = ""

    # ---- derived
    @property
    def precision(self) -> float:
        return self.true_positives / self.pred_facts if self.pred_facts else 0.0

    @property
    def recall(self) -> float:
        return self.true_positives / self.truth_facts if self.truth_facts else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    @property
    def value_accuracy(self) -> float:
        return self.value_matches / self.true_positives if self.true_positives else 0.0

    @property
    def mapping_accuracy(self) -> float:
        return self.mapping_matches / self.true_positives if self.true_positives else 0.0

    @property
    def period_accuracy(self) -> float:
        return self.period_matches / self.true_positives if self.true_positives else 0.0

    @property
    def unit_accuracy(self) -> float:
        return self.unit_matches / self.true_positives if self.true_positives else 0.0

    @property
    def evidence_accuracy(self) -> float:
        return self.evidence_matches / self.true_positives if self.true_positives else 0.0

    @property
    def statement_accuracy(self) -> float:
        return self.statements_correct / self.statements_expected if self.statements_expected else 0.0

    @property
    def review_recall(self) -> float:
        return self.review_caught / self.review_expected if self.review_expected else 1.0

    def to_dict(self) -> dict:
        return {
            "case_id": self.case_id,
            "file": self.file,
            "ok": self.ok,
            "status": self.status,
            "statements": {
                "expected": self.statements_expected,
                "found": self.statements_found,
                "correct": self.statements_correct,
                "accuracy": round(self.statement_accuracy, 4),
            },
            "extraction": {
                "truth": self.truth_facts,
                "predicted": self.pred_facts,
                "tp": self.true_positives,
                "precision": round(self.precision, 4),
                "recall": round(self.recall, 4),
                "f1": round(self.f1, 4),
                "missing": self.missing_keys[:10],
                "extra": self.extra_keys[:10],
            },
            "value_exact_match": round(self.value_accuracy, 4),
            "mapping_accuracy": round(self.mapping_accuracy, 4),
            "period_accuracy": round(self.period_accuracy, 4),
            "unit_accuracy": round(self.unit_accuracy, 4),
            "evidence_accuracy": round(self.evidence_accuracy, 4),
            "schema_compliant": self.schema_compliant,
            "schema_errors": self.schema_errors[:5],
            "review": {
                "expected": self.review_expected,
                "caught": self.review_caught,
                "false_alarms": self.review_false_alarms,
                "recall": round(self.review_recall, 4),
            },
            "duration_s": round(self.duration_s, 3),
            "llm_calls": self.llm_calls,
            "llm_cost_usd": round(self.llm_cost_usd, 6),
        }


def _schema_errors(result: ReaderResult) -> list[str]:
    try:
        import jsonschema
    except ImportError:  # pragma: no cover
        return []
    instance = json.loads(result.model_dump_json())
    validator = jsonschema.Draft202012Validator(result_json_schema())
    return [f"{'/'.join(str(p) for p in e.path)}: {e.message}" for e in validator.iter_errors(instance)]


def score_case(expected: dict, result: ReaderResult, *, duration_s: float = 0.0) -> CaseScore:
    score = CaseScore(
        case_id=expected.get("case_id", "unknown"),
        file=expected.get("file", result.report.document.file),
        ok=True,
        status=result.status.value,
        duration_s=duration_s or result.metrics.total_duration_ms / 1000,
        llm_cost_usd=result.llm_usage.estimated_cost_usd,
        llm_calls=result.llm_usage.calls,
    )

    expected_statements = set(expected.get("statements", []))
    found_statements = {s.statement.value for s in result.report.statements if s.facts}
    score.statements_expected = len(expected_statements) or 3
    score.statements_found = len(found_statements)
    score.statements_correct = len(expected_statements & found_statements)

    truth = {expected_key(item): item for item in expected.get("facts", [])}
    pred = {fact_key(f): f for f in result.report.all_facts}

    score.truth_facts = len(truth)
    score.pred_facts = len(pred)
    tp_keys = set(truth) & set(pred)
    score.true_positives = len(tp_keys)
    score.missing_keys = sorted("|".join(k) for k in set(truth) - set(pred))
    score.extra_keys = sorted("|".join(k) for k in set(pred) - set(truth))

    for key in tp_keys:
        exp, fact = truth[key], pred[key]
        exp_value = _dec(exp.get("value"))
        if fact.value_status is ValueStatus.PRESENT:
            matched = fact.value is not None and fact.value == exp_value
        else:
            matched = exp_value is None and fact.value_status is not ValueStatus.PRESENT
        if matched:
            score.value_matches += 1
        else:
            score.value_mismatches.append(f"{'|'.join(key)}: expected {exp.get('value')} got {fact.value}")

        if fact.canonical_name == exp.get("canonical_name"):
            score.mapping_matches += 1
        else:
            score.mapping_mismatches.append(
                f"{'|'.join(key)}: expected {exp.get('canonical_name')} got {fact.canonical_name}"
            )
        if fact.period_type.value == exp.get("period_type", fact.period_type.value):
            score.period_matches += 1
        if (fact.currency or None) == (exp.get("currency") or None) and fact.unit == exp.get("unit", "currency"):
            score.unit_matches += 1
        if expected.get("format") == "xbrl" or exp.get("page") is None:
            score.evidence_matches += 1
        elif fact.source.page == exp.get("page"):
            score.evidence_matches += 1

    expected_review = expected.get("review_expected", [])
    score.review_expected = len(expected_review)
    flagged = {normalize_label(r.fact_id or "") for r in result.review_queue if r.status == "open"}
    flagged_labels = {
        (r.statement.value if r.statement else "", normalize_label(str(r.context.get("original_name", ""))))
        for r in result.review_queue
        if r.status == "open"
    }
    for item in expected_review:
        key = (item["statement"], normalize_label(item.get("original_name", "")))
        if key in flagged_labels:
            score.review_caught += 1
    score.review_false_alarms = max(0, len([r for r in result.review_queue if r.status == "open"]) - score.review_caught)

    errors = _schema_errors(result)
    score.schema_compliant = not errors
    score.schema_errors = errors
    return score


def aggregate(scores: Iterable[CaseScore]) -> dict:
    scores = list(scores)
    if not scores:
        return {"documents_evaluated": 0}

    def mean(fn) -> float:
        return round(sum(fn(s) for s in scores) / len(scores), 4)

    micro_tp = sum(s.true_positives for s in scores)
    micro_pred = sum(s.pred_facts for s in scores)
    micro_truth = sum(s.truth_facts for s in scores)
    precision = micro_tp / micro_pred if micro_pred else 0.0
    recall = micro_tp / micro_truth if micro_truth else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    return {
        "documents_evaluated": len(scores),
        "statement_detection_accuracy": mean(lambda s: s.statement_accuracy),
        "fact_precision": round(precision, 4),
        "fact_recall": round(recall, 4),
        "fact_f1": round(f1, 4),
        "value_exact_match_rate": mean(lambda s: s.value_accuracy),
        "mapping_accuracy": mean(lambda s: s.mapping_accuracy),
        "period_accuracy": mean(lambda s: s.period_accuracy),
        "unit_accuracy": mean(lambda s: s.unit_accuracy),
        "evidence_accuracy": mean(lambda s: s.evidence_accuracy),
        "schema_compliance_rate": mean(lambda s: 1.0 if s.schema_compliant else 0.0),
        "review_recall": mean(lambda s: s.review_recall),
        "review_false_alarms_total": sum(s.review_false_alarms for s in scores),
        "avg_duration_s": round(sum(s.duration_s for s in scores) / len(scores), 3),
        "total_llm_calls": sum(s.llm_calls for s in scores),
        "total_llm_cost_usd": round(sum(s.llm_cost_usd for s in scores), 6),
    }


__all__ = ["CaseScore", "aggregate", "expected_key", "fact_key", "score_case"]
