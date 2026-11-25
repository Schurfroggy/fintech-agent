"""Separate intention-to-test metrics; no schema-dependent label erasure."""
def score(pred, ref):
    a = pred.get("assessment") or {}
    numeric = ref["kind"] == "numeric"
    correct = a.get("label") == ref["label"]
    return {"case_id": pred["case_id"], "arm_id": pred["arm_id"], "kind": ref["kind"],
            "label_accuracy": int(correct), "json_valid_rate": int(bool(a.get("json_valid"))),
            "schema_valid_rate": int(bool(a.get("schema_valid"))),
            "source_traceability_rate": int(bool(a.get("source_valid"))),
            "calculation_pass_rate": int(bool(a.get("calculation_valid"))) if numeric else None,
            "operand_usage_compliance_rate": int(bool(a.get("operand_usage_valid"))) if numeric else None,
            "joint_success_rate": int(correct and bool(a.get("contract_valid"))),
            "review_rate": int(a.get("label") == "review"), "tokens": pred["tokens"],
            "model_calls": pred["model_calls"], "status": pred["status"]}


def aggregate(scored):
    groups = []
    for arm in ("E-F1", "E-A1"):
        for kind in ("all", "ie", "numeric"):
            rr = [r for r in scored if r["arm_id"] == arm and (kind == "all" or r["kind"] == kind)]
            for metric in ("label_accuracy", "json_valid_rate", "schema_valid_rate", "source_traceability_rate", "calculation_pass_rate", "operand_usage_compliance_rate", "joint_success_rate", "review_rate", "tokens", "model_calls"):
                eligible = [r for r in rr if r[metric] is not None]
                num, den = sum(r[metric] for r in eligible), len(eligible)
                groups.append({"arm_id": arm, "kind": kind, "metric": metric, "numerator": num, "denominator": den,
                               "value": num/den if den else None, "reason": None if den else "not_applicable_no_numeric_cases"})
    return groups
