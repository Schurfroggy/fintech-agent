"""Independent strict field scorer for compact-v4 R00 calibration.

This module has no project imports, network calls, subprocesses or write effects.
References use ``value_base``; outputs use ``value`` and their declared ``unit``.
Reader values are already in base units: a native ``scale`` is never applied twice.

The matching population is the frozen applicable (statement, concept) slots.
Every nonempty output for such a slot counts in O, including invalid numbers,
incorrect periods and duplicate rows. No candidate is selected or discarded by
its amount, period, currency or scope. Correct outputs match a gold slot at most
once. Rows outside the frozen common-field (statement, concept) scope are diagnostic
only, even when their concept occurs in a different statement's target slot.

Revision 2 corrects the original scorer's undocumented bare-concept fallback.
It does not change references, amounts, tolerances, prediction rows or runs.
By default, target membership uses the exact (statement, concept) pair.
An explicit target_slot can assert an intended slot, independently of returned
metadata, only when that intent was recorded by the preregistered adapter.
The scorer never infers intended statement membership from concept alone.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import math
import random
from typing import Any


SCORER_VERSION = "r00-scoring/2.0"

SCORABLE_STATUS = frozenset({"completed", "partial"})
STATUSES = SCORABLE_STATUS | {
    "failed", "timeout", "invalid_output", "budget_blocked", "not_run",
}
UNITS = {
    "currency": ("currency", 0), "元": ("currency", 0),
    "千元": ("currency", 3), "万元": ("currency", 4),
    "百万元": ("currency", 6), "亿元": ("currency", 8),
    "shares": ("shares", 0), "股": ("shares", 0), "万股": ("shares", 4),
    "per_share": ("per_share", 0), "元/股": ("per_share", 0),
    "pure": ("pure", 0),
}


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def number(value: Any) -> Decimal | None:
    """Reject booleans, nonfinite numbers and unnormalized numeric strings."""
    if value is None or isinstance(value, (bool, dict, list, tuple)):
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return result if result.is_finite() else None


def nonempty(value: Any) -> bool:
    # Zero is an answer; malformed placeholders such as '-' are attempted values.
    return value is not None and not (isinstance(value, str) and not value.strip())


def _slot(row: dict) -> str:
    explicit = row.get("target_slot")
    if explicit is not None:
        if not isinstance(explicit, str) or not explicit:
            raise ValueError("target_slot must be a nonempty string")
        return explicit
    return f"{row.get('statement')}/{row.get('concept')}"


def _counts(c: int, o: int, g: int) -> dict:
    if min(c, o, g) < 0 or c > min(o, g):
        raise ValueError("Inconsistent C/O/G counts")
    return {"C": c, "O": o, "G": g,
            "precision": c / o if o else None,
            "recall": c / g if g else None}


def _validate_references(rows: list[dict]) -> tuple[dict, set]:
    targets, excluded, seen = {}, set(), set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Reference rows must be objects")
        if not isinstance(row.get("statement"), str) or not isinstance(row.get("concept"), str):
            raise ValueError("Reference needs statement and concept")
        slot = _slot(row)
        if slot in seen:
            raise ValueError(f"Duplicate reference slot: {slot}")
        seen.add(slot)
        if type(row.get("applicable", True)) is not bool:
            raise ValueError("Reference applicability must be Boolean")
        if not row.get("applicable", True):
            excluded.add(slot)
            continue
        if number(row.get("value_base")) is None:
            raise ValueError(f"Missing or nonfinite reference amount: {slot}")
        if row.get("unit") not in {"currency", "shares", "per_share", "pure"}:
            raise ValueError(f"Reference amount must be in a known base unit: {slot}")
        if not isinstance(row.get("period"), str) or not row["period"]:
            raise ValueError(f"Missing reference period: {slot}")
        if not isinstance(row.get("scope"), str) or not row["scope"]:
            raise ValueError(f"Missing reference scope: {slot}")
        if row["unit"] in {"currency", "per_share"} and not row.get("currency"):
            raise ValueError(f"Missing reference currency: {slot}")
        targets[slot] = row
    return targets, excluded


def _mismatches(target: dict, output: dict) -> list[str]:
    reasons = [key for key in ("statement", "concept", "period", "scope", "currency")
               if output.get(key) != target.get(key)]
    if output.get("value_status", "present") != "present":
        reasons.append("value_status")
    predicted = number(output.get("value"))
    if predicted is None:
        reasons.append("invalid_value")
    unit = UNITS.get(output.get("unit"), (None, 0))
    if unit[0] != target["unit"]:
        reasons.append("unit")
    elif predicted is not None:
        # Rational arithmetic prevents Decimal context rounding for very large
        # values or tiny fractional amounts during unit conversion.
        value = Fraction(predicted) * (10 ** unit[1])
        if value != Fraction(number(target["value_base"])):
            reasons.append("amount")
    return reasons


def score_case(reference_rows: list[dict], output_rows: list[dict] | None, *,
               status: str = "completed", case_id: str | None = None,
               issuer_id: str | None = None, arm_id: str | None = None) -> dict:
    """Return JSON-safe counts and both target/output-level audit records.

    A failure with no output should be passed as ``[]``. A failed status with
    residual rows retains their O contributions but cannot earn C; use partial
    when an actually delivered structured partial result is scoreable.
    """
    if status not in STATUSES:
        raise ValueError(f"Unrecognized execution status: {status}")
    if not isinstance(reference_rows, list):
        raise ValueError("reference_rows must be a list")
    targets, excluded = _validate_references(reference_rows)
    if output_rows is None:
        output_rows = []
    if not isinstance(output_rows, list) or any(not isinstance(r, dict) for r in output_rows):
        raise ValueError("output_rows must be an array of objects or null")
    for key, supplied in (("case_id", case_id), ("issuer_id", issuer_id)):
        identities = {r[key] for r in reference_rows if r.get(key) is not None}
        if len(identities) > 1 or (supplied is not None and identities and identities != {supplied}):
            raise ValueError(f"Reference {key} mismatch")
    case_id = case_id or next((r.get("case_id") for r in reference_rows if r.get("case_id")), None)
    issuer_id = issuer_id or next((r.get("issuer_id") for r in reference_rows if r.get("issuer_id")), None)
    common = {"case_id": case_id, "issuer_id": issuer_id, "arm_id": arm_id,
              "execution_status": status}
    by_slot = {slot: [] for slot in targets}
    matched, output_scores = set(), []
    # Scope is the frozen compound slot. A concept can legitimately occur in
    # several statements; that alone never establishes intended target identity.
    for index, row in enumerate(output_rows):
        slot = _slot(row)
        in_scope = slot in targets
        attempted = nonempty(row.get("value"))
        count_o = int(in_scope and attempted)
        correct = 0
        if not in_scope:
            reasons = ["reference_not_applicable" if slot in excluded else "outside_target_scope"]
        elif not attempted:
            reasons = ["empty_value"]
        else:
            reasons = _mismatches(targets[slot], row)
            if status not in SCORABLE_STATUS:
                reasons.append("unscoreable_execution_status")
            if not reasons:
                if slot in matched:
                    reasons = ["duplicate_correct_output"]
                else:
                    correct = 1
                    matched.add(slot)
                    reasons = ["correct"]
        item = {**common, "output_id": row.get("output_id", f"output-{index + 1:04d}"),
                "output_index": index, "target_id": slot if in_scope else None,
                "target_statement": targets[slot]["statement"] if in_scope else None,
                "in_scope": in_scope, "nonempty": attempted,
                "C": correct, "O": count_o, "reason_codes": reasons,
                "source_id": row.get("source_id"), "output": _json_safe(row)}
        output_scores.append(item)
        if in_scope:
            by_slot[slot].append(item)
    target_scores = []
    for slot, target in targets.items():
        candidates = by_slot[slot]
        c, o = int(slot in matched), sum(r["O"] for r in candidates)
        reasons = ["correct"] if c else sorted({reason for r in candidates for reason in r["reason_codes"]})
        if not candidates:
            reasons = ["missing_output"]
        target_scores.append({**common, "target_id": slot, "statement": target["statement"],
                              "concept": target["concept"], **_counts(c, o, 1),
                              "reason_codes": reasons,
                              "reference": _json_safe(target),
                              "output_indices": [r["output_index"] for r in candidates]})
    statements = sorted({row["statement"] for row in targets.values()})
    by_statement = []
    for statement in statements:
        group = [r for r in target_scores if r["statement"] == statement]
        by_statement.append({**common, "statement": statement,
                             **_counts(sum(r["C"] for r in group), sum(r["O"] for r in group), len(group))})
    counts = _counts(len(matched), sum(r["O"] for r in output_scores), len(targets))
    return {**common, **counts, "counts": counts,
            "n_output_rows": len(output_rows),
            "n_outside_scope": sum(not r["in_scope"] for r in output_scores),
            "excluded_reference_slots": sorted(excluded),
            "target_scores": target_scores, "output_scores": output_scores,
            "by_statement": by_statement}


def score_predictions(references: list[dict], predictions: list[dict], *,
                      expected_arms: tuple[str, ...] | None = None) -> list[dict]:
    """Convenience adapter for frozen reference rows and runner predictions.

    Predictions use case_id, issuer_id, arm_id, status, result (the field array),
    and attempt=1. This function never substitutes a later attempt. Every frozen
    case must have an explicit record for each arm (including failed/not_run).
    R00 callers should pass expected_arms=("R-U", "R-V", "R-P"); otherwise the
    observed arm set is used for general-purpose fixture/calibration scoring.
    """
    refs = defaultdict(list)
    for row in references:
        refs[row["case_id"]].append(row)
    seen, scored = set(), []
    for prediction in predictions:
        key = (prediction["case_id"], prediction["arm_id"])
        attempt = prediction.get("attempt", 1)
        if key in seen or type(attempt) is not int or attempt != 1:
            raise ValueError("Duplicate prediction or non-first attempt")
        seen.add(key)
        if prediction["case_id"] not in refs:
            raise ValueError("Prediction case lacks a frozen reference")
        result = score_case(refs[prediction["case_id"]], prediction.get("result"),
                            status=prediction["status"], case_id=prediction["case_id"],
                            issuer_id=prediction.get("issuer_id"), arm_id=prediction["arm_id"])
        for name in ("protocol_version", "run_id", "experiment_id", "exp_id", "attempt", "input_sha256"):
            if name in prediction:
                result[name] = prediction[name]
        scored.append(result)
    arms = set(expected_arms) if expected_arms is not None else {p["arm_id"] for p in predictions}
    planned = {(cid, arm) for cid in refs for arm in arms}
    if (refs and not arms) or seen != planned:
        raise ValueError("Every frozen case/arm needs one explicit first-attempt status record")
    return scored


def _aggregate(rows: list[dict]) -> dict:
    counts = _counts(*(sum(r[k] for r in rows) for k in ("C", "O", "G")))
    statuses = Counter(r["execution_status"] for r in rows)
    return {**counts, "n_cases": len(rows),
            "n_valid": sum(statuses[s] for s in SCORABLE_STATUS),
            "status_counts": dict(sorted(statuses.items()))}


def _percentile(values: list[float], probability: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    rank = (len(values) - 1) * probability
    lower = int(rank)
    upper = min(lower + 1, len(values) - 1)
    return values[lower] + (values[upper] - values[lower]) * (rank - lower)


def paired_bootstrap(case_results: list[dict], left: str, right: str, *,
                     replicates: int = 2000, seed: int = 42) -> list[dict]:
    """Descriptive paired company bootstrap for micro Precision/Recall differences.

    Every sampled company carries all its cases. Undefined precision replicates
    are explicitly counted; they are never imputed as zero or one.
    """
    if type(replicates) is not int or replicates < 0:
        raise ValueError("replicates must be a nonnegative integer")
    selected = [r for r in case_results if r["arm_id"] in {left, right}]
    pairs, clusters = {}, defaultdict(lambda: defaultdict(list))
    for row in selected:
        if not row.get("issuer_id") or not row.get("case_id"):
            raise ValueError("Paired bootstrap requires issuer_id and case_id")
        key = row["case_id"], row["arm_id"]
        if key in pairs:
            raise ValueError("Duplicate case/arm in paired bootstrap")
        pairs[key] = row
        clusters[row["issuer_id"]][row["arm_id"]].append(row)
    case_ids = sorted({r["case_id"] for r in selected})
    for cid in case_ids:
        if (cid, left) not in pairs or (cid, right) not in pairs:
            raise ValueError("Paired comparison is missing a planned case/arm")
        if pairs[cid, left]["issuer_id"] != pairs[cid, right]["issuer_id"]:
            raise ValueError("Paired comparison issuer mismatch")
        if pairs[cid, left]["G"] != pairs[cid, right]["G"]:
            raise ValueError("Paired comparison changed the reference denominator")
    issuer_ids = sorted(clusters)
    point = {arm: _aggregate([r for r in selected if r["arm_id"] == arm]) for arm in (left, right)}
    draws = {"precision": [], "recall": []}
    rng = random.Random(seed)
    actual_replicates = replicates if len(issuer_ids) >= 2 else 0
    for _ in range(actual_replicates):
        picked = [rng.choice(issuer_ids) for _ in issuer_ids]
        sums = {arm: _aggregate([r for issuer in picked for r in clusters[issuer][arm]])
                for arm in (left, right)}
        for metric in draws:
            a, b = sums[left][metric], sums[right][metric]
            if a is not None and b is not None:
                draws[metric].append(a - b)
    results = []
    for metric, values in draws.items():
        a, b = point[left][metric], point[right][metric]
        results.append({"contrast": f"{left}-{right}", "metric_id": f"read_{metric}",
                        "delta": a - b if a is not None and b is not None else None,
                        "lower": _percentile(values, 0.025), "upper": _percentile(values, 0.975),
                        "n_companies": len(issuer_ids), "n_cases": len(case_ids),
                        "requested_replicates": replicates, "replicates": actual_replicates,
                        "defined_replicates": len(values),
                        "undefined_replicates": actual_replicates - len(values),
                        "seed": seed, "interval_type": "paired_company_percentile_bootstrap",
                        "use": "descriptive_development_calibration",
                        "reason": "fewer_than_two_companies" if len(issuer_ids) < 2 else
                                  "bootstrap_disabled" if not replicates else None})
    return results


def aggregate_cases(case_results: list[dict], *, bootstrap_reps: int = 0,
                    seed: int = 42) -> dict:
    """Return micro totals by arm/company/statement and optional paired intervals."""
    keys = [(r.get("case_id"), r.get("arm_id")) for r in case_results]
    if len(set(keys)) != len(keys) or any(None in key for key in keys):
        raise ValueError("Case summaries require unique case_id/arm_id")
    arms = sorted({r["arm_id"] for r in case_results})
    overall = [{"arm_id": arm, **_aggregate([r for r in case_results if r["arm_id"] == arm])}
               for arm in arms]
    company_groups, statement_groups = defaultdict(list), defaultdict(list)
    for row in case_results:
        company_groups[row.get("issuer_id") or row["case_id"], row["arm_id"]].append(row)
        for item in row["by_statement"]:
            statement_groups[row["arm_id"], item["statement"]].append(item)
    by_company = [{"issuer_id": issuer, "arm_id": arm, **_aggregate(rows)}
                  for (issuer, arm), rows in sorted(company_groups.items())]
    by_statement = [{"arm_id": arm, "statement": statement, **_aggregate(rows)}
                    for (arm, statement), rows in sorted(statement_groups.items())]
    comparisons = []
    if bootstrap_reps:
        for left, right in (("R-P", "R-U"), ("R-P", "R-V")):
            if {left, right} <= set(arms):
                comparisons.extend(paired_bootstrap(case_results, left, right,
                                                     replicates=bootstrap_reps, seed=seed))
    return {"overall": overall, "by_company": by_company,
            "by_statement": by_statement, "paired_bootstrap": comparisons}
