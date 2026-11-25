"""Case-level error F1; unresolved clean cases never become true negatives.

All methods share company-cluster bootstrap draws. FPR identification bounds are
distinct from confidence intervals. No outcome-dependent exclusion or resampling.
"""
from collections import Counter, defaultdict
import hashlib
import json
import math
import random

ARMS = ("N-E", "N-L", "N-H")


def score_cases(references, predictions):
    refs = {r["case_id"]: r for r in references}
    assert len(refs) == len(references)
    expected = {(cid, arm) for cid in refs for arm in ARMS}
    assert len(predictions) == len(expected) and {(p["case_id"], p["arm_id"]) for p in predictions} == expected
    scored = []
    for pred in predictions:
        ref = refs[pred["case_id"]]
        assert type(ref["has_error"]) is bool and pred["issuer_id"] == ref["issuer_id"] and pred["attempt"] == 1
        verdict = pred["result"]["verdict"] if pred["status"] == "completed" else None
        assert verdict in {None, "difference", "no_difference", "review"}
        alarm = verdict == "difference"
        resolved = verdict in {"difference", "no_difference"}
        error = ref["has_error"]
        evidence = set((pred.get("result") or {}).get("evidence_ids", []))
        target = ref.get("error_location")
        # Target localization is diagnostic only and never changes TP/FP/FN.
        from n01_methods import RULE_OPERANDS
        result = pred.get("result") or {}
        target_hit = bool(alarm and error and ((target in result.get("affected_targets", []) and target in evidence)
                          or any(target in RULE_OPERANDS[code] and set(RULE_OPERANDS[code]) <= evidence for code in result.get("rule_ids", []))))
        scored.append({**{k: pred[k] for k in ("protocol_version", "run_id", "experiment_id", "case_id", "issuer_id", "arm_id", "attempt")},
                       "stratum": ref["stratum"], "has_error": error, "verdict": verdict, "status": pred["status"],
                       "TP": int(error and alarm), "FP": int(not error and alarm), "FN": int(error and not alarm),
                       "TN": int(not error and verdict == "no_difference"), "U_clean": int(not error and not resolved),
                       "n_clean": int(not error), "n_error": int(error), "resolved": int(resolved),
                       "review": int(verdict == "review"), "target_hit": target_hit if error else None,
                       "tokens": pred["tokens"], "model_calls": pred["model_calls"],
                       "unknown_reserved_tokens": pred.get("unknown_reserved_tokens", 0), "error_code": pred["error_code"]})
    return scored


def totals(rows):
    names = ("TP", "FP", "FN", "TN", "U_clean", "n_clean", "n_error", "resolved", "review", "tokens", "model_calls", "unknown_reserved_tokens")
    c = {k: sum(r[k] for r in rows) for k in names}
    den = 2 * c["TP"] + c["FP"] + c["FN"]
    c.update(n_cases=len(rows), f1=2*c["TP"]/den if den else None,
             precision=c["TP"]/(c["TP"]+c["FP"]) if c["TP"]+c["FP"] else None,
             recall=c["TP"]/(c["TP"]+c["FN"]) if c["TP"]+c["FN"] else None,
             fpr=c["FP"]/c["n_clean"] if c["n_clean"] and not c["U_clean"] else None,
             fpr_identification_lower=c["FP"]/c["n_clean"] if c["n_clean"] else None,
             fpr_identification_upper=(c["FP"]+c["U_clean"])/c["n_clean"] if c["n_clean"] else None,
             mean_tokens=c["tokens"]/len(rows) if rows else None,
             n_valid=c["resolved"], n_unresolved=len(rows)-c["resolved"],
             n_format_valid=sum(r["status"] == "completed" for r in rows),
             target_hits=sum(bool(r["target_hit"]) for r in rows),
             status_counts=dict(Counter(r["status"] for r in rows)))
    return c


def wilson(k, n):
    if not n:
        return {"lower": None, "upper": None, "reason": "zero_denominator"}
    z = 1.959963984540054
    p = k/n
    den = 1+z*z/n
    center = (p+z*z/(2*n))/den
    radius = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return {"lower": max(0, center-radius), "upper": min(1, center+radius), "reason": None, "type": "Wilson_two_sided95"}


def percentile(values, p):
    v = sorted(values)
    index = (len(v)-1)*p
    low = int(index)
    high = min(low+1, len(v)-1)
    return v[low]+(v[high]-v[low])*(index-low)


def interval(values, requested):
    valid = [v for v in values if v is not None]
    reason = "no_defined_replicates" if not valid else "degenerate_bootstrap_distribution" if min(valid) == max(valid) else None
    lower = percentile(valid, .025) if reason is None else None
    upper = percentile(valid, .975) if reason is None else None
    if reason is None and lower == upper:
        lower = upper = None
        reason = "collapsed_percentile_interval"
    return {"lower": lower, "upper": upper, "reason": reason,
            "status": "unavailable" if reason else "conditional_on_defined_replicates" if len(valid) < requested else "ok",
            "valid_replicates": len(valid), "undefined_replicates": requested-len(valid), "requested_replicates": requested,
            "type": "company_paired_bootstrap_percentile95"}


def aggregate(scored, replicates=2000, seed=42):
    groups = defaultdict(list)
    for r in scored:
        groups[r["issuer_id"], r["arm_id"]].append(r)
    companies = sorted({r["issuer_id"] for r in scored})
    points = {a: totals([r for r in scored if r["arm_id"] == a]) for a in ARMS}
    metrics = ("f1", "precision", "recall", "mean_tokens")
    draws = {(a, m): [] for a in ARMS for m in metrics}
    contrasts = ("f1", "fpr", "fpr_identification_lower", "fpr_identification_upper", "mean_tokens")
    paired = {m: [] for m in contrasts}
    rng = random.Random(seed)
    schedule = hashlib.sha256()
    # Preaggregate company counts to keep a 2000-draw audit inexpensive.
    company_points = {(c, a): totals(groups[c, a]) for c in companies for a in ARMS}
    def sum_draw(indices, arm):
        selected = [company_points[companies[i], arm] for i in indices]
        c = {k: sum(r[k] for r in selected) for k in ("TP", "FP", "FN", "U_clean", "n_clean", "tokens", "n_cases")}
        d = 2*c["TP"]+c["FP"]+c["FN"]
        return {"f1": 2*c["TP"]/d if d else None,
                "precision": c["TP"]/(c["TP"]+c["FP"]) if c["TP"]+c["FP"] else None,
                "recall": c["TP"]/(c["TP"]+c["FN"]) if c["TP"]+c["FN"] else None,
                "fpr": c["FP"]/c["n_clean"] if c["n_clean"] and not c["U_clean"] else None,
                "fpr_identification_lower": c["FP"]/c["n_clean"] if c["n_clean"] else None,
                "fpr_identification_upper": (c["FP"]+c["U_clean"])/c["n_clean"] if c["n_clean"] else None,
                "mean_tokens": c["tokens"]/c["n_cases"]}
    for _ in range(replicates):
        indices = [rng.randrange(len(companies)) for _ in companies]
        schedule.update((json.dumps(indices, separators=(",", ":"))+"\n").encode())
        values = {a: sum_draw(indices, a) for a in ARMS}
        for a in ARMS:
            for m in metrics:
                draws[a, m].append(values[a][m])
        for m in contrasts:
            # FPR identification bounds for H-L use cross endpoints, not lower-lower.
            lm, rm = (("fpr_identification_lower", "fpr_identification_upper") if m == "fpr_identification_lower" else
                      ("fpr_identification_upper", "fpr_identification_lower") if m == "fpr_identification_upper" else (m, m))
            x, y = values["N-H"][lm], values["N-L"][rm]
            paired[m].append(x-y if x is not None and y is not None else None)
    overall = []
    for a in ARMS:
        r = {"arm_id": a, **points[a]}
        r["intervals"] = {m: interval(draws[a, m], replicates) for m in metrics}
        r["fpr_interval"] = wilson(r["FP"], r["n_clean"]) if not r["U_clean"] else {"lower": None, "upper": None, "reason": "unresolved_clean_cases_use_identification_bounds"}
        r["fpr_identification_endpoint_wilson"] = {"lower_endpoint": wilson(r["FP"], r["n_clean"]),
                                                     "upper_endpoint": wilson(r["FP"]+r["U_clean"], r["n_clean"])}
        overall.append(r)
    differences = []
    for m in contrasts:
        lm, rm = (("fpr_identification_lower", "fpr_identification_upper") if m == "fpr_identification_lower" else
                  ("fpr_identification_upper", "fpr_identification_lower") if m == "fpr_identification_upper" else (m, m))
        x, y = points["N-H"][lm], points["N-L"][rm]
        point = x-y if x is not None and y is not None else None
        ci = interval(paired[m], replicates)
        if m == "fpr" and point is None:
            ci.update(lower=None, upper=None, status="unavailable", reason="unresolved_clean_cases_use_identification_bounds")
        differences.append({"contrast": "N-H−N-L", "metric": m, "difference": point, **ci})
    return {"overall": overall, "paired": differences, "bootstrap_companies": len(companies),
            "bootstrap_replicates": replicates, "seed": seed, "shared_draw_schedule_sha256": schedule.hexdigest()}
