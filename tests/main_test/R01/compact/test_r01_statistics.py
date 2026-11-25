"""Pure offline fixtures for R01 statistics; no reader or API invocation."""

from collections import Counter
import copy
import hashlib
import json
import random

import pytest

from r01_statistics import (
    ARMS, _interval, aggregate_r01, score_r01_predictions,
)


def rows_for(companies):
    rows = []
    for index, counts in enumerate(companies):
        for arm in ARMS:
            c, o, g = counts[arm]
            rows.append({"case_id": f"case-{index}", "issuer_id": f"issuer-{index}",
                         "arm_id": arm, "execution_status": "completed",
                         "C": c, "O": o, "G": g, "batch_id": index // 30})
    return rows


def mixed_rows():
    return rows_for([
        {"R-U": (0, 1, 2), "R-V": (1, 2, 2), "R-P": (2, 2, 2)},
        {"R-U": (2, 5, 6), "R-V": (4, 5, 6), "R-P": (3, 4, 6)},
        {"R-U": (1, 3, 4), "R-V": (1, 2, 4), "R-P": (2, 3, 4)},
    ])


def arm_row(result, arm):
    return next(r for r in result["overall"] if r["arm_id"] == arm)


def pair_row(result, right, metric):
    return next(r for r in result["paired"] if r["right_arm"] == right and r["metric"] == metric)


def manual_quantile(values, p):
    vals = sorted(values)
    index = (len(vals) - 1) * p
    low = int(index)
    weight = index - low
    return vals[low] * (1 - weight) + vals[min(low + 1, len(vals) - 1)] * weight


def test_fixed_seed_order_invariance_json_and_no_mutation():
    rows = mixed_rows()
    before = copy.deepcopy(rows)
    first = aggregate_r01(rows)
    second = aggregate_r01(list(reversed(rows)))
    assert first == second
    assert rows == before
    assert first["bootstrap"]["requested_replicates"] == 2000
    assert first["bootstrap"]["seed"] == 42
    json.dumps(first, allow_nan=False)
    different_seed = aggregate_r01(rows, seed=43)
    assert first["bootstrap"]["draw_index_sha256"] != different_seed["bootstrap"]["draw_index_sha256"]


def test_shared_draws_match_independent_manual_micro_computation():
    rows = mixed_rows()
    count = 127
    result = aggregate_r01(rows, replicates=count)
    lookup = {(r["issuer_id"], r["arm_id"]): r for r in rows}
    rng = random.Random(42)
    vectors = {(arm, metric): [] for arm in ARMS for metric in ("precision", "recall")}
    deltas = {(arm, metric): [] for arm in ("R-U", "R-V") for metric in ("precision", "recall")}
    h = hashlib.sha256()
    for _ in range(count):
        ids = [rng.randrange(3) for _ in range(3)]
        h.update((json.dumps(ids, separators=(",", ":")) + "\n").encode())
        for arm in ARMS:
            group = [lookup[f"issuer-{i}", arm] for i in ids]
            c, o, g = (sum(r[k] for r in group) for k in ("C", "O", "G"))
            vectors[arm, "precision"].append(c / o)
            vectors[arm, "recall"].append(c / g)
        for right, metric in deltas:
            deltas[right, metric].append(vectors["R-P", metric][-1] - vectors[right, metric][-1])
    assert result["bootstrap"]["draw_index_sha256"] == h.hexdigest()
    for (arm, metric), values in vectors.items():
        interval = arm_row(result, arm)[f"{metric}_interval"]
        assert interval["lower"] == pytest.approx(manual_quantile(values, 0.025))
        assert interval["upper"] == pytest.approx(manual_quantile(values, 0.975))
        assert interval["valid_replicates"] == count
    for (right, metric), values in deltas.items():
        interval = pair_row(result, right, metric)
        assert interval["lower"] == pytest.approx(manual_quantile(values, 0.025))
        assert interval["upper"] == pytest.approx(manual_quantile(values, 0.975))


def test_micro_ratios_are_not_macro_company_means():
    rows = rows_for([{a: (1, 1, 1) for a in ARMS}, {a: (0, 9, 9) for a in ARMS}])
    result = aggregate_r01(rows, replicates=100)
    for row in result["overall"]:
        assert (row["C"], row["O"], row["G"]) == (1, 10, 10)
        assert row["precision"] == row["recall"] == 0.1
        assert row["precision"] != 0.5


def test_identical_methods_use_pairing_and_return_null_for_zero_delta_ci():
    rows = rows_for([{a: (1, 1, 2) for a in ARMS}, {a: (0, 3, 4) for a in ARMS}])
    result = aggregate_r01(rows, replicates=200)
    assert arm_row(result, "R-P")["recall_interval"]["status"] == "ok"
    for row in result["paired"]:
        assert row["delta"] == row["difference"] == 0
        assert row["lower"] is row["upper"] is None
        assert row["reason"] == "degenerate_bootstrap_distribution"
        assert row["valid_replicates"] == 200


@pytest.mark.parametrize("counts", [(0, 3, 4), (4, 4, 4)])
def test_uniform_zero_and_perfect_scores_have_no_deterministic_ci(counts):
    result = aggregate_r01(rows_for([{a: counts for a in ARMS}] * 3), replicates=50)
    for row in result["overall"]:
        for metric in ("precision", "recall"):
            interval = row[f"{metric}_interval"]
            assert interval["lower"] is interval["upper"] is None
            assert interval["reason"] == "degenerate_bootstrap_distribution"
            assert row[metric] == (0 if counts[0] == 0 else 1)


def test_failed_company_keeps_reference_denominator_and_partial_output_counts():
    rows = rows_for([{a: (0, 0, 4) for a in ARMS}, {a: (1, 2, 4) for a in ARMS}])
    for row in rows:
        row["execution_status"] = "timeout" if row["case_id"] == "case-0" else "partial"
    result = aggregate_r01(rows, replicates=400)
    for row in result["overall"]:
        assert (row["C"], row["O"], row["G"]) == (1, 2, 8)
        assert row["precision"] == 0.5
        assert row["recall"] == 0.125
        assert row["status_counts"] == {"partial": 1, "timeout": 1}
        assert row["n_scoreable_cases"] == 1
        ci = row["precision_interval"]
        assert 0 < ci["undefined_replicates"] < 400
        assert ci["valid_replicates"] + ci["undefined_replicates"] == 400
        assert ci["zero_denominator_replicates"] == ci["undefined_replicates"]
        assert sum(ci["zero_denominator_patterns"].values()) == ci["undefined_replicates"]
        assert row["recall_interval"]["undefined_replicates"] == 0


def test_empty_output_all_cases_has_null_precision_and_no_invented_zero():
    result = aggregate_r01(rows_for([{a: (0, 0, 5) for a in ARMS}] * 2), replicates=100)
    for row in result["overall"]:
        assert row["precision"] is None
        assert row["recall"] == 0
        assert row["G"] == 10
        ci = row["precision_interval"]
        assert ci["valid_replicates"] == 0
        assert ci["undefined_replicates"] == 100
        assert ci["reason"] == "all_replicates_have_zero_denominator"
    assert pair_row(result, "R-U", "precision")["difference"] is None


def test_partial_zero_denominators_are_conditional_and_pairwise_undefined_patterns():
    rows = rows_for([
        {"R-U": (0, 0, 2), "R-V": (1, 2, 2), "R-P": (0, 0, 2)},
        {"R-U": (0, 0, 2), "R-V": (1, 2, 2), "R-P": (1, 2, 2)},
        {"R-U": (1, 2, 2), "R-V": (1, 2, 2), "R-P": (2, 2, 2)},
    ])
    result = aggregate_r01(rows, replicates=1000)
    ci = arm_row(result, "R-P")["precision_interval"]
    assert ci["status"] == "conditional_on_defined_replicates"
    assert ci["lower"] is not None and ci["upper"] is not None
    contrast = pair_row(result, "R-U", "precision")
    assert set(contrast["zero_denominator_patterns"]) == {"R-P+R-U", "R-U"}
    assert sum(contrast["zero_denominator_patterns"].values()) == contrast["undefined_replicates"]
    assert contrast["valid_replicates"] + contrast["undefined_replicates"] == 1000


def test_no_applicable_fields_has_null_recall_and_explicit_invalid_denominators():
    result = aggregate_r01(rows_for([{a: (0, 0, 0) for a in ARMS}] * 2), replicates=30)
    for row in result["overall"]:
        assert row["recall"] is None
        assert row["recall_interval"]["undefined_replicates"] == 30


def test_company_clusters_carry_all_cases_and_ignore_batches():
    rows = mixed_rows()
    for row in rows:
        if row["issuer_id"] == "issuer-1":
            row["issuer_id"] = "issuer-0"
    result = aggregate_r01(rows, replicates=200)
    assert result["n_companies"] == 2 and result["n_cases"] == 3
    assert all(r["n_cases"] == 2 for r in result["by_company"] if r["issuer_id"] == "issuer-0")
    rewritten = copy.deepcopy(rows)
    for index, row in enumerate(rewritten):
        row["batch_id"] = str(index)
    assert aggregate_r01(rewritten, replicates=200) == result
    merged = []
    for issuer in ("issuer-0", "issuer-2"):
        for arm in ARMS:
            group = [r for r in rows if r["issuer_id"] == issuer and r["arm_id"] == arm]
            merged.append({"case_id": issuer, "issuer_id": issuer, "arm_id": arm,
                           "execution_status": "completed",
                           **{k: sum(r[k] for r in group) for k in ("C", "O", "G")}})
    collapsed = aggregate_r01(merged, replicates=200)
    assert result["paired"] == collapsed["paired"]
    assert result["bootstrap"]["draw_index_sha256"] == collapsed["bootstrap"]["draw_index_sha256"]


def test_single_company_and_disabled_bootstrap_report_zero_attempted():
    single = aggregate_r01(rows_for([{a: (1, 2, 3) for a in ARMS}]))
    ci = arm_row(single, "R-U")["recall_interval"]
    assert ci["reason"] == "fewer_than_two_companies"
    assert ci["attempted_replicates"] == ci["valid_replicates"] == ci["undefined_replicates"] == 0
    assert single["bootstrap"]["draw_index_sha256"] is None
    disabled = aggregate_r01(mixed_rows(), replicates=0)
    assert arm_row(disabled, "R-U")["recall_interval"]["reason"] == "bootstrap_disabled"


def test_one_replicate_and_collapsed_percentile_interval_are_not_confidence():
    result = aggregate_r01(mixed_rows(), replicates=1)
    assert arm_row(result, "R-U")["recall_interval"]["reason"] == "fewer_than_two_valid_replicates"
    ci = _interval([0.0] * 999 + [1.0], 1000, 1000, 90, Counter())
    assert ci["reason"] == "collapsed_percentile_interval"
    assert ci["lower"] is ci["upper"] is None


@pytest.mark.parametrize("mutation", [
    lambda r: r.pop(),
    lambda r: r.append(copy.deepcopy(r[0])),
    lambda r: r[0].update(issuer_id="wrong"),
    lambda r: r[0].update(G=99),
    lambda r: r[0].update(C=True),
    lambda r: r[0].update(O=-1),
    lambda r: r[0].update(C=5),
    lambda r: r[0].update(arm_id="other"),
    lambda r: r[0].update(execution_status="unknown"),
    lambda r: r[1].update(execution_status="failed"),
    lambda r: r[0].update(attempt=2),
    lambda r: r[0].update(attempt=True),
    lambda r: r[0].update(case_id=""),
])
def test_invalid_or_unpaired_results_rejected(mutation):
    rows = mixed_rows()
    mutation(rows)
    with pytest.raises(ValueError):
        aggregate_r01(rows, replicates=20)


@pytest.mark.parametrize("kwargs", [{"replicates": -1}, {"replicates": True},
                                    {"replicates": 1.5}, {"seed": True}, {"seed": "42"}])
def test_invalid_bootstrap_settings_rejected(kwargs):
    with pytest.raises(ValueError):
        aggregate_r01(mixed_rows(), **kwargs)


def test_empty_case_population_rejected():
    with pytest.raises(ValueError):
        aggregate_r01([])


def test_frozen_scorer_wrapper_preserves_wrong_period_and_duplicate_denominators():
    reference = {"case_id": "c", "issuer_id": "i", "statement": "CF", "concept": "cash",
                 "period": "2025", "scope": "consolidated", "currency": "CNY",
                 "unit": "currency", "value_base": "12.34"}
    good = {k: v for k, v in reference.items() if k not in {"case_id", "issuer_id", "value_base"}}
    good["value"] = "12.34"
    predictions = [
        {"case_id": "c", "issuer_id": "i", "arm_id": "R-U", "status": "timeout", "result": []},
        {"case_id": "c", "issuer_id": "i", "arm_id": "R-V", "status": "completed",
         "result": [{**good, "period": "2024"}]},
        {"case_id": "c", "issuer_id": "i", "arm_id": "R-P", "status": "completed",
         "result": [good, dict(good)]},
    ]
    scored = score_r01_predictions([reference], predictions)
    observed = {r["arm_id"]: (r["C"], r["O"], r["G"]) for r in scored}
    assert observed == {"R-U": (0, 0, 1), "R-V": (0, 1, 1), "R-P": (1, 2, 1)}
    result = aggregate_r01(scored, replicates=0)
    assert arm_row(result, "R-P")["precision"] == 0.5
    with pytest.raises(ValueError):
        score_r01_predictions([reference], predictions[:-1])
