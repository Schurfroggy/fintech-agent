"""R01 first-attempt summaries and paired company bootstrap (offline only).

Field matching is delegated unchanged to the frozen R00 scorer version 2.
This module never invokes a reader, retries a case, filters failed companies,
or treats execution batches as independent statistical observations. The caller
must check the frozen R01 manifest (90 companies); small fixtures and incomplete
execution batches can be summarized, but are not the final R01 population.

All methods and contrasts share one sequence of company bootstrap draws.
Undefined ratios are counted rather than imputed. Intervals conditional on
defined draws are explicitly identified. Fully degenerate distributions and
collapsed percentile intervals return null endpoints, including perfect scores.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import importlib.util
import json
from pathlib import Path
import random


STATISTICS_VERSION = "r01-statistics/1.0"
ARMS = ("R-U", "R-V", "R-P")
METRICS = ("precision", "recall")
CONTRASTS = (("R-P", "R-U"), ("R-P", "R-V"))
SCORER_SHA256 = "f992a7d5ffa17218763725d071daafb43436b3761e4daf6f7c6fa10a90240bb9"


@lru_cache(maxsize=1)
def _scorer():
    path = Path(__file__).resolve().parents[1] / "r00_scoring_v2.py"
    if hashlib.sha256(path.read_bytes()).hexdigest() != SCORER_SHA256:
        raise RuntimeError("Frozen R00 v2 scorer checksum changed")
    spec = importlib.util.spec_from_file_location("_r01_frozen_r00_scoring_v2", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def score_r01_predictions(references: list[dict], predictions: list[dict]) -> list[dict]:
    """Use frozen strict slot/period/value scoring and require all three arms."""
    return _scorer().score_predictions(references, predictions, expected_arms=ARMS)


def _validate(rows: list[dict]) -> None:
    if not isinstance(rows, list) or not rows:
        raise ValueError("case_results must be a nonempty list")
    pairs = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each case result must be an object")
        for key in ("case_id", "issuer_id"):
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise ValueError(f"Missing or invalid {key}")
        if row.get("arm_id") not in ARMS:
            raise ValueError("R01 requires R-U, R-V and R-P arms only")
        if row.get("execution_status") not in _scorer().STATUSES:
            raise ValueError("Unrecognized execution_status")
        if any(type(row.get(k)) is not int or row[k] < 0 for k in ("C", "O", "G")):
            raise ValueError("C/O/G must be nonnegative integers")
        if row["C"] > min(row["O"], row["G"]):
            raise ValueError("Inconsistent C/O/G counts")
        if row["execution_status"] not in _scorer().SCORABLE_STATUS and row["C"]:
            raise ValueError("Failed/non-scoreable cases cannot receive C")
        if row.get("attempt", 1) != 1 or type(row.get("attempt", 1)) is not int:
            raise ValueError("Only first attempts may enter R01 statistics")
        key = (row["case_id"], row["arm_id"])
        if key in pairs:
            raise ValueError("Duplicate case/arm")
        pairs[key] = row
    for cid in sorted({r["case_id"] for r in rows}):
        if any((cid, arm) not in pairs for arm in ARMS):
            raise ValueError("Each planned case requires all three arms, including failures")
        paired = [pairs[cid, arm] for arm in ARMS]
        if len({r["issuer_id"] for r in paired}) != 1:
            raise ValueError("Paired case issuer mismatch")
        if len({r["G"] for r in paired}) != 1:
            raise ValueError("Paired case reference denominator mismatch")


def _count_sum(rows: list[dict]) -> dict:
    c, o, g = (sum(r[k] for r in rows) for k in ("C", "O", "G"))
    statuses = Counter(r["execution_status"] for r in rows)
    return {"C": c, "O": o, "G": g, "precision": c / o if o else None,
            "recall": c / g if g else None, "n_cases": len(rows),
            "n_scoreable_cases": sum(statuses[s] for s in _scorer().SCORABLE_STATUS),
            "status_counts": dict(sorted(statuses.items()))}


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    rank = (len(ordered) - 1) * probability
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def _interval(values: list[float], requested: int, attempted: int,
              n_companies: int, undefined_patterns: Counter) -> dict:
    """Report denominators before deciding whether a percentile CI is usable."""
    valid = len(values)
    undefined = attempted - valid
    reason = None
    low = high = None
    if n_companies < 2:
        reason = "fewer_than_two_companies"
    elif requested == 0:
        reason = "bootstrap_disabled"
    elif valid == 0:
        reason = "all_replicates_have_zero_denominator"
    elif valid < 2:
        reason = "fewer_than_two_valid_replicates"
    elif min(values) == max(values):
        reason = "degenerate_bootstrap_distribution"
    else:
        low, high = _percentile(values, 0.025), _percentile(values, 0.975)
        if low == high:
            low = high = None
            reason = "collapsed_percentile_interval"
    status = "unavailable" if reason else "conditional_on_defined_replicates" if undefined else "ok"
    return {"lower": low, "upper": high, "confidence_level": 0.95,
            "status": status, "reason": reason,
            "requested_replicates": requested, "attempted_replicates": attempted,
            "valid_replicates": valid, "undefined_replicates": undefined,
            "zero_denominator_replicates": undefined,
            "zero_denominator_patterns": dict(sorted(undefined_patterns.items())),
            "percentile_interpolation": "linear_at_(n-1)*p"}


def aggregate_r01(case_results: list[dict], replicates: int = 2000,
                  seed: int = 42) -> dict:
    """Return JSON-safe micro scores, intervals and paired differences.

    Ratios and differences are fractions (0.01 means one percentage point), not
    percentages. Failed/timeout/empty-output cases retain the complete G. An
    undefined precision is null. Case identifiers and company identifiers must
    match across arms. Input rows and their batch metadata are never modified.
    """
    if type(replicates) is not int or replicates < 0:
        raise ValueError("replicates must be a nonnegative integer")
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    _validate(case_results)
    groups = defaultdict(list)
    for row in case_results:
        groups[row["issuer_id"], row["arm_id"]].append(row)
    issuers = sorted({r["issuer_id"] for r in case_results})
    n = len(issuers)
    by_company = [{"issuer_id": issuer, "arm_id": arm,
                   **_count_sum(groups[issuer, arm])}
                  for issuer in issuers for arm in ARMS]
    company_counts = {(r["issuer_id"], r["arm_id"]): r for r in by_company}
    overall = [{"arm_id": arm, **_count_sum([r for r in case_results if r["arm_id"] == arm])}
               for arm in ARMS]
    points = {r["arm_id"]: r for r in overall}
    arm_keys = [(arm, metric) for arm in ARMS for metric in METRICS]
    pair_keys = [(left, right, metric) for left, right in CONTRASTS for metric in METRICS]
    distributions = {key: [] for key in arm_keys + pair_keys}
    undefined_patterns = {key: Counter() for key in distributions}
    rng = random.Random(seed)
    draw_hash = hashlib.sha256()
    attempted = replicates if n >= 2 else 0
    for _ in range(attempted):
        # Draw once, then carry every case and all arms belonging to each issuer.
        indices = [rng.randrange(n) for _ in range(n)]
        draw_hash.update((json.dumps(indices, separators=(",", ":")) + "\n").encode("ascii"))
        values = {}
        for arm in ARMS:
            c, o, g = (sum(company_counts[issuers[i], arm][k] for i in indices)
                       for k in ("C", "O", "G"))
            for metric, denominator in (("precision", o), ("recall", g)):
                key = (arm, metric)
                values[key] = c / denominator if denominator else None
                if denominator:
                    distributions[key].append(values[key])
                else:
                    undefined_patterns[key][arm] += 1
        for left, right, metric in pair_keys:
            key = (left, right, metric)
            a, b = values[left, metric], values[right, metric]
            if a is not None and b is not None:
                distributions[key].append(a - b)
            else:
                missing = [arm for arm in (left, right) if values[arm, metric] is None]
                undefined_patterns[key]["+".join(missing)] += 1
    for row in overall:
        arm = row["arm_id"]
        for metric in METRICS:
            row[f"{metric}_interval"] = _interval(
                distributions[arm, metric], replicates, attempted, n,
                undefined_patterns[arm, metric])
    paired = []
    for left, right, metric in pair_keys:
        a, b = points[left][metric], points[right][metric]
        key = (left, right, metric)
        paired.append({"contrast": f"{left}-{right}", "metric_id": f"read_{metric}",
                       "metric": metric,
                       "role": "primary" if (right, metric) == ("R-U", "recall") else "supplementary",
                       "left_arm": left, "right_arm": right,
                       "left_counts": {k: points[left][k] for k in ("C", "O", "G")},
                       "right_counts": {k: points[right][k] for k in ("C", "O", "G")},
                       "delta": a - b if a is not None and b is not None else None,
                       "difference": a - b if a is not None and b is not None else None,
                       **_interval(distributions[key], replicates, attempted, n,
                                   undefined_patterns[key])})
    intervals = [row[f"{metric}_interval"] for row in overall for metric in METRICS] + paired
    return {"statistics_version": STATISTICS_VERSION,
            "scorer_version": _scorer().SCORER_VERSION, "scorer_sha256": SCORER_SHA256,
            "status": "complete" if all(r["status"] == "ok" for r in intervals)
                      else "complete_with_interval_limitations",
            "n_companies": n, "n_cases": len(case_results) // len(ARMS),
            "overall": overall, "paired": paired, "by_company": by_company,
            "bootstrap": {"sampling_unit": "company", "seed": seed,
                          "requested_replicates": replicates, "attempted_replicates": attempted,
                          "confidence_level": 0.95, "interval_type": "paired_company_percentile_bootstrap",
                          "company_order": issuers, "shared_draws_all_arms_and_contrasts": True,
                          "draw_index_sha256": draw_hash.hexdigest() if attempted else None,
                          "draw_hash_encoding": "newline-terminated compact JSON index lists, UTF-8",
                          "undefined_policy": "exclude undefined ratios; report valid/undefined counts and conditional intervals",
                          "degenerate_policy": "null endpoints; observed estimates and C/O/G retained",
                          "batch_policy": "batch metadata does not define the sampling unit",
                          "interpretation": "company-sampling uncertainty; no inference-time stochastic repetition",
                          "manifest_policy": "caller must separately verify the frozen 90-company R01 roster"}}
