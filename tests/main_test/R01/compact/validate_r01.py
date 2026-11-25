"""Read-only independent R01 integrity/count audit; never changes an acceptance gate.

The arithmetic below deliberately does not call the experiment scorer. Scope is
the exact (statement, concept) pair, including when a concept appears elsewhere.
This module does not execute a method, load an API client, or write an artifact.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
LOCAL = ROOT / "local-experiments"
ARMS = ("R-U", "R-V", "R-P")
BATCHES = ("batch01", "batch02", "batch03")
SCORABLE = {"completed", "partial"}
STATUSES = SCORABLE | {"failed", "timeout", "invalid_output", "budget_blocked", "not_run"}
# Frozen normalization contract, independently applied using rational arithmetic.
UNIT_FACTORS = {
    "currency": ("currency", 1), "元": ("currency", 1),
    "千元": ("currency", 1000), "万元": ("currency", 10000),
    "百万元": ("currency", 1000000), "亿元": ("currency", 100000000),
    "shares": ("shares", 1), "股": ("shares", 1), "万股": ("shares", 10000),
    "per_share": ("per_share", 1), "元/股": ("per_share", 1), "pure": ("pure", 1),
}


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _number(value):
    if isinstance(value, (bool, dict, list, tuple)) or value is None:
        return None
    try:
        numeric = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return Fraction(numeric) if numeric.is_finite() else None


def independent_counts(reference_rows, output_rows, status):
    """Return C/O/G and per-statement counts, without using the scorer.

    Failed execution retains every attempted target output in O and every
    applicable reference in G, but never earns C. Duplicate correct rows earn
    one C in total and each nonempty duplicate still increments O.
    """
    if status not in STATUSES:
        raise ValueError("Unknown execution status")
    targets = {}
    seen = set()
    for reference in reference_rows:
        key = reference["statement"], reference["concept"]
        if key in seen:
            raise ValueError("Duplicate reference slot")
        seen.add(key)
        if type(reference.get("applicable", True)) is not bool:
            raise ValueError("Reference applicability must be Boolean")
        if not reference.get("applicable", True):
            continue
        if _number(reference.get("value_base")) is None:
            raise ValueError("Applicable reference amount must be finite")
        targets[key] = reference
    if output_rows is None:
        output_rows = []
    if not isinstance(output_rows, list) or any(not isinstance(row, dict) for row in output_rows):
        raise ValueError("Outputs must be a list of objects")
    attempted = Counter()
    matched = set()
    output_counts = []
    for output in output_rows:
        # The reused worker never emits intended target overrides. Do not infer
        # a target from a bare concept or silently accept new routing metadata.
        if "target_slot" in output:
            raise ValueError("R01 worker contract does not emit target_slot")
        key = output.get("statement"), output.get("concept")
        value = output.get("value")
        if key not in targets or value is None or (isinstance(value, str) and not value.strip()):
            output_counts.append({"C": 0, "O": 0, "target_id": "/".join(key) if key in targets else None})
            continue
        attempted[key] += 1
        output_count = {"C": 0, "O": 1, "target_id": "/".join(key)}
        output_counts.append(output_count)
        if status not in SCORABLE or output.get("value_status", "present") != "present":
            continue
        reference = targets[key]
        predicted = _number(value)
        unit_kind, factor = UNIT_FACTORS.get(output.get("unit"), (None, 0))
        context_matches = all(output.get(k) == reference.get(k) for k in ("period", "currency", "scope"))
        if (predicted is not None and context_matches and unit_kind == reference.get("unit")
                and predicted * factor == _number(reference["value_base"])):
            output_count["C"] = int(key not in matched)
            matched.add(key)
    by_statement = {}
    for statement in sorted({key[0] for key in targets}):
        by_statement[statement] = (
            sum(key[0] == statement for key in matched),
            sum(value for key, value in attempted.items() if key[0] == statement),
            sum(key[0] == statement for key in targets),
        )
    return {"C": len(matched), "O": sum(attempted.values()), "G": len(targets),
            "by_statement": by_statement, "output_counts": output_counts,
            "target_counts": {"/".join(key): (int(key in matched), attempted[key], 1) for key in targets}}


def _git_state():
    def read(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)
    return {
        "head": read("rev-parse", "HEAD").decode().strip(),
        "branch": read("branch", "--show-current").decode().strip(),
        "status": read("status", "--porcelain", "--untracked-files=all").decode(),
        "tracked_diff_sha256": hashlib.sha256(read("diff", "--no-ext-diff", "--binary")).hexdigest(),
        "staged_diff_sha256": hashlib.sha256(read("diff", "--cached", "--no-ext-diff", "--binary")).hexdigest(),
    }


def _relative_file(base, value):
    path = (base / value).resolve()
    if not path.is_relative_to(base.resolve()):
        raise ValueError("Artifact path leaves its declared directory")
    return path


def _reader_fields(native):
    fields = []
    for statement in native["report"]["statements"]:
        for fact in statement["facts"]:
            if fact.get("value") is None:
                continue
            start, end = fact.get("period_start"), fact["period_end"]
            fields.append({
                "statement": fact["statement"], "concept": fact["canonical_name"],
                "period": f"{start}/{end}" if start else end,
                "currency": fact.get("currency") or (statement["currency"] if fact["unit"] == "per_share" else None),
                "scope": fact["consolidation_scope"], "value": format(Decimal(str(fact["value"])), "f"),
                "unit": fact["unit"], "source_id": "reader.json#" + fact["fact_id"],
            })
    return fields


def validate(run: Path) -> dict:
    """Validate finalized R01 artifacts and return checks; do not write or approve."""
    run = Path(run).resolve()
    checks = []

    def check(name, passed, detail=None):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    def read_json(path, default=None):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            check("read JSON: " + str(path), False, type(exc).__name__)
            return {} if default is None else default

    def read_rows(path):
        try:
            return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        except (OSError, ValueError) as exc:
            check("read JSONL: " + str(path), False, type(exc).__name__)
            return []

    def hash_map(name, mapping, base):
        failures = []
        if not isinstance(mapping, dict) or not mapping:
            check(name, False, "missing or empty hash map")
            return
        for relative, expected in mapping.items():
            try:
                if sha256(_relative_file(base, relative)) != expected:
                    failures.append(relative)
            except (OSError, ValueError, TypeError):
                failures.append(relative)
        check(name, not failures, {"count": len(mapping), "mismatches": failures})

    manifest = read_json(run / "manifest.json")
    started = read_json(run / "manifest.started.json")
    registry = read_json(run / "freeze/freeze.json")
    acceptance_path = manifest.get("acceptance_path")
    acceptance = {}
    if acceptance_path:
        try:
            acceptance_file = _relative_file(ROOT, acceptance_path)
            acceptance = read_json(acceptance_file)
            check("frozen user acceptance record", sha256(acceptance_file) == manifest.get("acceptance_sha256"))
        except (OSError, ValueError, TypeError) as exc:
            check("frozen user acceptance record", False, str(exc))
    else:
        check("frozen user acceptance record", False, "acceptance_path missing")
    check("R00 acceptance authorizes only R01", acceptance.get("accepted_experiment") == "R00"
          and acceptance.get("next_authorized_experiment") == "R01"
          and acceptance.get("successor_after_R01_authorized") is False)
    check("accepted source map agrees with manifest", len(acceptance.get("accepted_source_sha256", {})) == 3
          and acceptance.get("accepted_source_sha256") == manifest.get("accepted_source_sha256"))
    try:
        repair_file = _relative_file(ROOT, acceptance["accepted_repair_path"]) / "repair.finished.json"
        repair = read_json(repair_file)
        check("accepted repair provenance", sha256(repair_file) == acceptance.get("repair_record_sha256")
              and repair.get("source_sha256") == acceptance.get("accepted_source_sha256"))
        regression_file = _relative_file(ROOT, acceptance["accepted_repair_regression"]) / "results.json"
        check("accepted regression provenance", sha256(regression_file) == acceptance.get("regression_results_sha256"))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        check("accepted repair provenance", False, str(exc))
    cases = read_rows(run / "cases.jsonl")
    predictions = read_rows(run / "predictions.jsonl")
    references = read_rows(run / "freeze/reference/facts.jsonl")
    case_map = {row.get("case_id"): row for row in cases}
    check("90 unique held-out companies", len(cases) == len(case_map) == len({c.get("issuer_id") for c in cases}) == 90
          and all(c.get("split") == "test" for c in cases))
    check("three preassigned batches of 30", Counter(c.get("batch") for c in cases) == Counter({batch: 30 for batch in BATCHES}))
    check("reference freeze ready for prediction", registry.get("ready_for_predictions") is True
          and registry.get("split") == "test" and registry.get("case_count") == 90
          and registry.get("blocking_issue_count") == 0 and registry.get("dry_run") is False)
    try:
        dev_run = _relative_file(LOCAL / "runs/compact-v4/R00", acceptance["accepted_run_id"])
        development = read_rows(dev_run / "freeze/visible/cases.jsonl")
        dev_ids = {case.get("issuer_id") for case in development}
        test_ids = {case.get("issuer_id") for case in cases}
        check("90 test companies exclude accepted 10 dev companies", len(dev_ids) == 10
              and all(case.get("split") == "dev" for case in development) and dev_ids.isdisjoint(test_ids))
        dev_targets = read_json(dev_run / "freeze/visible/target_fields.json", [])
        test_targets = read_json(run / "freeze/visible/target_fields.json", [])
        check("common target inventory unchanged after dev", len(dev_targets) == 36 and test_targets == dev_targets)
    except (ValueError, KeyError, TypeError) as exc:
        check("development/test separation", False, str(exc))
    check("copied cases equal frozen visible cases", cases == read_rows(run / "freeze/visible/cases.jsonl"))
    expected = {(case_id, arm) for case_id in case_map for arm in ARMS}
    keys = [(p.get("case_id"), p.get("arm_id")) for p in predictions]
    check("270 unique first attempts", len(keys) == len(set(keys)) == 270 and set(keys) == expected
          and all(type(p.get("attempt")) is int and p["attempt"] == 1 for p in predictions))
    check("known terminal statuses retained", all(p.get("status") in STATUSES for p in predictions))
    check("R01 manifest identity", manifest.get("experiment_id") == "R01" and manifest.get("run_id") == run.name
          and manifest.get("planned_cases") == 90 and manifest.get("planned_condition_runs") == 270)
    check("prediction identities and batches", all(
        p.get("experiment_id") == "R01" and p.get("run_id") == run.name
        and p.get("issuer_id") == case_map.get(p.get("case_id"), {}).get("issuer_id")
        and ("batch" not in p or p["batch"] == case_map.get(p.get("case_id"), {}).get("batch")) for p in predictions))
    try:
        request_empty = (run / "requests.jsonl").read_bytes() == b""
    except OSError:
        request_empty = False
    check("zero request log and model usage", request_empty and all(
        type(p.get("model_calls")) is int and p["model_calls"] == 0
        and type(p.get("tokens")) is int and p["tokens"] == 0 for p in predictions))
    check("zero model budget", manifest.get("budget", {}).get("max_calls", manifest.get("max_calls")) == 0
          and manifest.get("budget", {}).get("max_tokens", manifest.get("max_tokens")) == 0 and manifest.get("model") is None)

    by_reference = defaultdict(list)
    for reference in references:
        by_reference[reference.get("case_id")].append(reference)
    check("reference company coverage", set(by_reference) == set(case_map)
          and all(r.get("issuer_id") == case_map.get(r.get("case_id"), {}).get("issuer_id") for r in references))
    check("frozen reference field counts", registry.get("expected_common_field_count") == 36
          and len(references) == registry.get("reference_field_total") == 3240
          and dict(Counter(r.get("case_id") for r in references)) == registry.get("reference_field_counts")
          and all(len(values) == 36 for values in by_reference.values()))
    independent = {}
    by_case = defaultdict(dict)
    for case_id, case in case_map.items():
        check(case_id + ":frozen public input", read_json(run / "inputs" / (case_id + ".json")) == {**case, "run_id": run.name})
        try:
            input_ok = sha256(_relative_file(ROOT, case["pdf_path"])) == case["pdf_sha256"]
        except (OSError, KeyError, ValueError):
            input_ok = False
        check(case_id + ":PDF hash", input_ok)
    for prediction in predictions:
        case_id, arm = prediction.get("case_id"), prediction.get("arm_id")
        label = f"{case_id}:{arm}"
        by_case[case_id][arm] = prediction
        try:
            independent[case_id, arm] = independent_counts(by_reference[case_id], prediction.get("result"), prediction.get("status"))
        except (ValueError, KeyError, TypeError) as exc:
            check(label + ":independent scoring contract", False, str(exc))
        check(label + ":input identity", prediction.get("input_sha256") == case_map.get(case_id, {}).get("pdf_sha256"))
        check(label + ":outer guard", prediction.get("guard_events") == [])
        raw_dir = run / "raw" / str(case_id) / str(arm)
        raw_path = prediction.get("raw_output_path")
        if raw_path:
            try:
                raw = read_json(_relative_file(run, raw_path))
                check(label + ":original worker fields", raw.get("fields") == prediction.get("result")
                      and raw.get("status") == prediction.get("status"))
                check(label + ":worker identity and zero usage", all(raw.get(k) == prediction.get(k)
                      for k in ("case_id", "issuer_id", "arm_id", "input_sha256", "model_calls", "tokens")))
            except (ValueError, TypeError) as exc:
                check(label + ":native path", False, str(exc))
        else:
            check(label + ":missing native result is explicit failure", prediction.get("status") not in SCORABLE
                  and not prediction.get("result") and bool(prediction.get("error_code")))
        if prediction.get("workbook_path"):
            try:
                workbook_ok = sha256(_relative_file(run, prediction["workbook_path"])) == prediction.get("workbook_sha256")
            except (OSError, ValueError, TypeError):
                workbook_ok = False
            check(label + ":workbook hash", workbook_ok)
        else:
            check(label + ":missing workbook is explicit failure", prediction.get("status") not in SCORABLE
                  and prediction.get("workbook_sha256") is None)
        child_guard = raw_dir / "extractor_guard.json"
        if arm in {"R-U", "R-V"} and prediction.get("status") in SCORABLE:
            check(label + ":extractor guard exists", child_guard.is_file())
        if child_guard.exists():
            check(label + ":extractor guard", read_json(child_guard).get("events") == [])
        # Inspect even residual raw results not accepted by a timed-out runner.
        if (raw_dir / "result.json").exists():
            check(label + ":residual worker guard", read_json(raw_dir / "result.json").get("guard_events") == [])
        reader_path = prediction.get("reader_path")
        if arm == "R-P" and prediction.get("status") in SCORABLE:
            check(label + ":Reader artifact recorded", bool(reader_path))
        if reader_path:
            try:
                native = read_json(_relative_file(run, reader_path))
                check(label + ":native Reader zero usage", all(native.get("llm_usage", {}).get(k) == 0
                      for k in ("calls", "prompt_tokens", "completion_tokens")))
                check(label + ":native Reader projection", _reader_fields(native) == prediction.get("result"))
                from jsonschema import Draft202012Validator
                schema = read_json(ROOT / "schemas/reader_output.schema.json")
                schema_errors = list(Draft202012Validator(schema).iter_errors(native))
                check(label + ":native Reader schema", not schema_errors, [e.message for e in schema_errors[:3]])
            except (ImportError, ValueError, TypeError, KeyError) as exc:
                check(label + ":native Reader integrity", False, str(exc))

    for case_id, conditions in by_case.items():
        rv, rp = conditions.get("R-V", {}), conditions.get("R-P", {})
        if rv.get("workbook_path") and rp.get("workbook_path"):
            try:
                paired = sha256(_relative_file(run, rv["workbook_path"])) == sha256(_relative_file(run, rp["workbook_path"]))
            except (OSError, ValueError, TypeError):
                paired = False
            check(case_id + ":R-V/R-P byte pairing", paired and rv.get("workbook_sha256") == rp.get("workbook_sha256"))
        elif not rv.get("workbook_path"):
            check(case_id + ":dependency failure retained", rv.get("status") not in SCORABLE
                  and rp.get("status") == "failed" and rp.get("error_code") == "R-V_dependency_failed"
                  and not rp.get("result") and not rp.get("workbook_path"))
        else:
            check(case_id + ":Reader failure retained", rp.get("status") not in SCORABLE and bool(rp.get("error_code")))
        order = manifest.get("execution_order", {}).get(case_id)
        if order is not None:
            actual_order = [p.get("arm_id") for p in predictions if p.get("case_id") == case_id]
            check(case_id + ":frozen condition order", actual_order == order and set(order) == set(ARMS)
                  and order.index("R-V") < order.index("R-P"))

    scored = read_rows(run / "case_results.jsonl")
    score_keys = [(row.get("case_id"), row.get("arm_id")) for row in scored]
    check("all planned conditions are scored once", len(score_keys) == len(set(score_keys)) == 270 and set(score_keys) == expected)
    for row in scored:
        key = row.get("case_id"), row.get("arm_id")
        own = independent.get(key, {})
        check("independent C/O/G:" + ":".join(str(x) for x in key), all(row.get(k) == own.get(k) for k in ("C", "O", "G")))
        check("scored execution status:" + ":".join(str(x) for x in key), row.get("execution_status") == by_case.get(key[0], {}).get(key[1], {}).get("status"))
    target_scores = read_rows(run / "scores.jsonl")
    expected_targets = {(case_id, arm, target): value for (case_id, arm), item in independent.items()
                        for target, value in item["target_counts"].items()}
    observed_targets = [(x.get("case_id"), x.get("arm_id"), x.get("target_id")) for x in target_scores]
    check("target score coverage", len(observed_targets) == len(set(observed_targets)) == len(expected_targets)
          and set(observed_targets) == set(expected_targets))
    check("independent target-level C/O/G", all(
        (x.get("C"), x.get("O"), x.get("G")) == expected_targets.get((x.get("case_id"), x.get("arm_id"), x.get("target_id")))
        for x in target_scores))
    output_scores = read_rows(run / "output_scores.jsonl")
    expected_outputs = {(case_id, arm, index): counts for (case_id, arm), item in independent.items()
                        for index, counts in enumerate(item["output_counts"])}
    observed_outputs = [(x.get("case_id"), x.get("arm_id"), x.get("output_index")) for x in output_scores]
    check("output score coverage", len(observed_outputs) == len(set(observed_outputs)) == len(expected_outputs)
          and set(observed_outputs) == set(expected_outputs))
    check("independent output-level C/O", all(
        all(x.get(k) == expected_outputs.get((x.get("case_id"), x.get("arm_id"), x.get("output_index")), {}).get(k)
            for k in ("C", "O", "target_id")) for x in output_scores))
    check("output score original fields", all(
        x.get("output") == by_case[x["case_id"]][x["arm_id"]]["result"][x["output_index"]]
        for x in output_scores if (x.get("case_id"), x.get("arm_id"), x.get("output_index")) in expected_outputs))
    result = read_json(run / "results.json")
    overall = result.get("overall", [])
    check("three aggregate method rows", len(overall) == 3 and {x.get("arm_id") for x in overall} == set(ARMS))
    for row in overall:
        own = [value for (case_id, arm), value in independent.items() if arm == row.get("arm_id")]
        totals = {k: sum(item[k] for item in own) for k in ("C", "O", "G")}
        check(str(row.get("arm_id")) + ":aggregate counts", all(row.get(k) == totals[k] for k in totals))
        check(str(row.get("arm_id")) + ":aggregate Precision/Recall",
              row.get("precision") == (totals["C"] / totals["O"] if totals["O"] else None)
              and row.get("recall") == (totals["C"] / totals["G"] if totals["G"] else None))
    statement_rows = result.get("by_statement", [])
    expected_statement_rows = {(arm, statement) for (_, arm), value in independent.items() for statement in value["by_statement"]}
    check("aggregate statement coverage", len(statement_rows) == len(expected_statement_rows)
          and {(row.get("arm_id"), row.get("statement")) for row in statement_rows} == expected_statement_rows)
    for row in statement_rows:
        values = [item["by_statement"].get(row.get("statement"), (0, 0, 0))
                  for (case_id, arm), item in independent.items() if arm == row.get("arm_id")]
        check(str(row.get("arm_id")) + ":statement counts:" + str(row.get("statement")),
              tuple(row.get(k) for k in ("C", "O", "G")) == tuple(sum(v[i] for v in values) for i in range(3)))
    aggregate_by_arm = {row.get("arm_id"): row for row in overall}
    statistical_by_arm = {row.get("arm_id"): row for row in result.get("statistics", {}).get("overall", [])}
    check("statistics central counts agree", set(statistical_by_arm) == set(ARMS) and all(
        all(statistical_by_arm[arm].get(k) == aggregate_by_arm.get(arm, {}).get(k)
            for k in ("C", "O", "G", "precision", "recall")) for arm in statistical_by_arm))
    for filename in ("case_results.csv", "summary.csv"):
        try:
            with (run / filename).open(encoding="utf-8-sig", newline="") as stream:
                csv_rows = list(csv.DictReader(stream))
            check(filename + ":nonempty", bool(csv_rows))
            if filename == "case_results.csv":
                check("case CSV coverage", len(csv_rows) == 270 and {(x.get("case_id"), x.get("arm_id")) for x in csv_rows} == expected)
                check("case CSV status", all(x.get("status") == by_case.get(x.get("case_id"), {}).get(x.get("arm_id"), {}).get("status") for x in csv_rows))
                check("case CSV counts", all(tuple(int(x[k]) for k in ("C", "O", "G")) == tuple(independent[x["case_id"], x["arm_id"]][k] for k in ("C", "O", "G")) for x in csv_rows))
            else:
                check("summary CSV method coverage", {x.get("arm_id") for x in csv_rows} == set(ARMS))
                if "metric_id" in csv_rows[0]:
                    check("summary CSV six distinct metrics", len(csv_rows) == 6 and
                          {(x["arm_id"], x["metric_id"]) for x in csv_rows} ==
                          {(arm, metric) for arm in ARMS for metric in ("read_precision", "read_recall")})
                    check("summary CSV metric values", all(
                        int(x["numerator"]) == aggregate_by_arm[x["arm_id"]]["C"]
                        and int(x["denominator"]) == aggregate_by_arm[x["arm_id"]]["O" if x["metric_id"] == "read_precision" else "G"]
                        and (float(x["value"]) if x["value"] else None) == aggregate_by_arm[x["arm_id"]]["precision" if x["metric_id"] == "read_precision" else "recall"]
                        for x in csv_rows))
                    check("summary CSV intervals agree with statistics", all(
                        all((float(x[k]) if x[k] else None) ==
                            statistical_by_arm[x["arm_id"]][x["metric_id"].removeprefix("read_") + "_interval"][k]
                            for k in ("lower", "upper"))
                        and x["interval_status"] == statistical_by_arm[x["arm_id"]][x["metric_id"].removeprefix("read_") + "_interval"]["status"]
                        for x in csv_rows))
                    check("summary CSV planned and failure denominators", all(
                        int(x["n_planned"]) == int(x["n_attempted"]) == 90
                        and int(x["n_valid"]) == sum(p.get("arm_id") == x["arm_id"] and p.get("status") in SCORABLE for p in predictions)
                        and int(x["n_unresolved"]) == 90 - int(x["n_valid"])
                        and float(x["mean_tokens"]) == 0 for x in csv_rows))
                else:
                    check("summary CSV three method rows", len(csv_rows) == 3)
                    check("summary CSV counts and rates", all(
                        all(int(x[k]) == aggregate_by_arm[x["arm_id"]][k] for k in ("C", "O", "G"))
                        and all((float(x[k]) if x[k] else None) == aggregate_by_arm[x["arm_id"]][k] for k in ("precision", "recall"))
                        for x in csv_rows))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            check(filename + ":readable complete CSV", False, str(exc))

    for key in ("code_sha256", "protected_files_before", "git_before", "accepted_source_sha256", "plan_sha256", "freeze_sha256", "acceptance_path", "acceptance_sha256"):
        check("started/final freeze agreement:" + key, key in started and manifest.get(key) == started[key])
    hash_map("frozen experiment code", manifest.get("code_sha256"), ROOT)
    hash_map("protected project files", manifest.get("protected_files_before"), ROOT)
    hash_map("accepted repaired production source", manifest.get("accepted_source_sha256"), ROOT)
    hash_map("frozen reference artifacts", registry.get("files_sha256"), ROOT)
    for key in ("source_sha256", "code_and_contract_sha256"):
        if key in registry:
            hash_map("frozen registry:" + key, registry[key], ROOT)
    hash_map("final output artifacts", manifest.get("outputs_sha256"), run)
    try:
        check("frozen plan unchanged", sha256(LOCAL / "design-v4/plan.json") == manifest.get("plan_sha256"))
        check("frozen registry unchanged", sha256(run / "freeze/freeze.json") == manifest.get("freeze_sha256"))
        check("Git state unchanged", _git_state() == manifest.get("git_before"))
    except (OSError, subprocess.CalledProcessError) as exc:
        check("freeze/Git state readable", False, str(exc))
    state = read_json(LOCAL / "compact-v4/execution_state.json")
    accepted = state.get("user_accepted_experiments", [])
    check("R00 accepted and R01 pending user acceptance", state.get("current_experiment") == "R01"
          and state.get("run_id") == run.name
          and state.get("requires_user_acceptance_before_next") is True
          and "R00" in accepted and "R01" not in accepted)
    check("later experiments have not started", all(not (run.parents[1] / name).exists() for name in ("ONLINE-CAL", "N01")))
    passed = all(item["passed"] for item in checks)
    return {
        "status": "passed" if passed else "failed", "validated_at": datetime.now(timezone.utc).isoformat(),
        "run_id": run.name, "checks_passed": sum(item["passed"] for item in checks),
        "checks_failed": sum(not item["passed"] for item in checks), "checks": checks,
        "validator_sha256": sha256(__file__),
        "predictions_sha256": sha256(run / "predictions.jsonl") if (run / "predictions.jsonl").exists() else None,
        "manual_acceptance": "pending", "next_experiment_authorized": False,
        "method_boundary": "R-U/R-V retain frozen statement-level period projection; R-P applies accepted concept-level cash-balance periods. R-P reuses R-V workbook bytes and performs no new extraction.",
        "interpretation": "Technical integrity only; this function does not write a gate or approve the next experiment.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args()
    verification = validate(args.run_dir)
    print(json.dumps(verification, ensure_ascii=False, indent=2, allow_nan=False))
    raise SystemExit(0 if verification["status"] == "passed" else 1)
