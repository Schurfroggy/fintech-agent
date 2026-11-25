"""Intention-to-test accuracy and shared, four-stratum company bootstrap."""
from collections import Counter
import hashlib
import json
import random
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "n01"))
from n01_statistics import interval

ARMS = ("E-F1", "E-A1")


def score_cases(references, predictions):
    refs = {r["case_id"]: r for r in references}
    assert len(refs) == len(references) == len({r["issuer_id"] for r in references})
    assert len(predictions) == len(refs) * 2
    assert {(p["case_id"], p["arm_id"]) for p in predictions} == {(cid, a) for cid in refs for a in ARMS}
    scored = []
    for p in predictions:
        r = refs[p["case_id"]]
        assert p["issuer_id"] == r["issuer_id"] and p["attempt"] == 1
        label = p["result"]["label"] if p["status"] == "completed" else None
        assert label in {None, "review", "entailed", "refuted"}
        gold = {f"C{x}" for x in r["relevant_context"]}
        cited = set((p["result"] or {}).get("evidence_ids", [])) if p["status"] == "completed" else set()
        scored.append({**{k: p[k] for k in ("protocol_version", "run_id", "experiment_id", "case_id", "issuer_id", "arm_id", "attempt", "batch")},
                       "stratum": r["stratum"], "kind": r["stratum"].split("_")[0], "reference_label": r["label"],
                       "predicted_label": label, "status": p["status"], "error_code": p["error_code"],
                       "metric_id": "claim_accuracy", "score": int(label == r["label"]),
                       "numerator": int(label == r["label"]), "denominator": 1,
                       "resolved": int(label in {"entailed", "refuted"}), "review": int(label == "review"),
                       "citation_any_gold_id": int(bool(gold & cited)), "citation_all_gold_ids": int(bool(gold) and gold <= cited),
                       "citation_matched_ids": len(gold & cited), "citation_gold_ids": len(gold), "citation_predicted_ids": len(cited),
                       "citation_metric_status": "ID_overlap_only_not_evidence_sufficiency",
                       "tokens": p["tokens"], "model_calls": p["model_calls"], "elapsed_ms": p["elapsed_ms"],
                       "unknown_reserved_tokens": p["unknown_reserved_tokens"]})
    return scored


def totals(rr):
    n = len(rr)
    keys = ("score", "resolved", "review", "citation_any_gold_id", "citation_all_gold_ids", "tokens", "model_calls", "unknown_reserved_tokens")
    sums = {k: sum(r[k] for r in rr) for k in keys}
    return {**sums, "n_planned": n, "n_attempted": sum(r["model_calls"] > 0 for r in rr),
            "n_valid": sums["resolved"], "n_unresolved": n-sums["resolved"],
            "n_format_valid": sum(r["status"] == "completed" for r in rr),
            "correct": sums["score"], "claim_accuracy": sums["score"]/n if n else None,
            "mean_tokens": sums["tokens"]/n if n else None, "mean_calls": sums["model_calls"]/n if n else None,
            "status_counts": dict(Counter(r["status"] for r in rr)),
            "error_counts": dict(Counter(r["error_code"] for r in rr if r["error_code"])),
            "confusion_counts": dict(Counter(r["reference_label"]+"->"+str(r["predicted_label"]) for r in rr))}


def aggregate(scored, replicates=2000, seed=42):
    by = {(r["case_id"], r["arm_id"]): r for r in scored}
    strata = sorted({r["stratum"] for r in scored})
    ids = {s: sorted(r["case_id"] for r in scored if r["stratum"] == s and r["arm_id"] == ARMS[0]) for s in strata}
    draws = {(a, k): [] for a in ARMS for k in ("claim_accuracy", "mean_tokens")}
    differences = {k: [] for k in ("claim_accuracy", "mean_tokens")}
    rng, schedule = random.Random(seed), hashlib.sha256()
    for _ in range(replicates):
        selected = [rng.choice(ids[s]) for s in strata for _ in ids[s]]
        schedule.update((json.dumps(selected, separators=(",", ":"))+"\n").encode())
        for a in ARMS:
            for k, field in (("claim_accuracy", "score"), ("mean_tokens", "tokens")):
                draws[a, k].append(sum(by[c, a][field] for c in selected)/len(selected))
        for k in differences:
            differences[k].append(draws["E-A1", k][-1]-draws["E-F1", k][-1])
    def ci(values):
        return {**interval(values, replicates), "type": "four_stratum_company_paired_bootstrap_percentile95"}
    overall = [{"arm_id": a, **totals([r for r in scored if r["arm_id"] == a]),
                "intervals": {k: ci(draws[a, k]) for k in differences}} for a in ARMS]
    point = {r["arm_id"]: r for r in overall}
    return {"overall": overall,
            "paired": [{"contrast": "E-A1−E-F1", "metric": k,
                        "difference": point["E-A1"][k]-point["E-F1"][k], **ci(values)} for k, values in differences.items()],
            "bootstrap_companies": len(by)//2, "bootstrap_replicates": replicates, "seed": seed,
            "strata_quotas": {s: len(v) for s, v in ids.items()}, "shared_draw_schedule_sha256": schedule.hexdigest()}
