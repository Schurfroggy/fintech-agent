"""Validate the local two-case N00-pre record set without modifying any artifact."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "local-experiments/schemas/n00-pre.schema.json"
KEY = ("protocol_version", "run_id", "exp_id", "case_id", "arm_id", "attempt")
SUMMARY_FIELDS = ("protocol_version,run_id,exp_id,arm_id,stratum,metric_id,n_planned,"
                  "n_attempted,n_completed,n_pending,n_failed,numerator,denominator,value,unit").split(",")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def strict_loads(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"duplicate JSON property: {key}")
            result[key] = value
        return result

    def invalid(constant):
        raise ValueError(f"non-finite JSON number: {constant}")

    return json.loads(text, object_pairs_hook=unique, parse_constant=invalid)


def read_json(path):
    return strict_loads(path.read_text(encoding="utf-8"))


def read_jsonl(path):
    raw = path.read_bytes()
    require(not raw or (raw.endswith(b"\n") and b"\r" not in raw), f"{path.name}: LF required")
    try:
        return [strict_loads(line) for line in raw.decode("utf-8").splitlines()]
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def ratio(numerator, denominator, unit):
    return numerator / denominator * (100 if unit in {"%", "percent", "百分比"} else 1)


def verify_sources(cases):
    package = Path("annual-reports-10")
    sec = read_json(ROOT / package / "sec-filings.json")["GOOGL"]
    expected = {
        "300750": {str(package / "reports/300750-CATL-2025.pdf"): None},
        "GOOGL": {str(package / "reports" / sec["html_file"]): sec["html_sha256"],
                  str(package / "xbrl" / sec["file"]): sec["sha256"]},
    }
    require({r["issuer_id"] for r in cases} == set(expected), "expected CATL and GOOGL")
    for case in cases:
        issuer = case["issuer_id"]
        require(case["stratum"] == {"300750": "CN", "GOOGL": "US"}[issuer], f"{issuer}: stratum")
        files = {r["path"]: r["sha256"] for r in case["sources"]}
        require(len(files) == len(case["sources"]), f"{issuer}: duplicate source")
        require(files.keys() == expected[issuer].keys(), f"{issuer}: invalid source pairing")
        for name, expected_hash in expected[issuer].items():
            require(files[name] == file_hash(ROOT / name), f"{issuer}: source content hash disagrees")
            if expected_hash is not None:
                require(files[name] == expected_hash, f"{issuer}: wrong SEC accession content")


def validate(run_dir):
    run_dir = Path(run_dir).resolve()
    schema = read_json(SCHEMA)
    Draft202012Validator.check_schema(schema)

    def check(kind, payload):
        bound = dict(schema, **{"$ref": "#/$defs/" + kind})
        Draft202012Validator(bound).validate(payload)

    manifest = read_json(run_dir / "manifest.json")
    check("run", manifest)
    run_id = manifest["run_id"]
    if "protocol_sha256" in manifest:
        require(manifest["protocol_sha256"] == file_hash(ROOT / "实验测试规约.md"), "protocol hash mismatch")
    cases = read_jsonl(run_dir / "cases.jsonl")
    for case in cases:
        check("case", case)
    require(len(cases) == 2 and len({r["case_id"] for r in cases}) == 2, "two distinct cases required")
    verify_sources(cases)
    by_case = {r["case_id"]: r for r in cases}
    require(not read_jsonl(run_dir / "requests.jsonl"), "offline requests ledger must be empty")
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    require(run_id in report, "report does not identify this run")

    predictions = {}
    for pred in read_jsonl(run_dir / "predictions.jsonl"):
        check("prediction", pred)
        key = tuple(pred[f] for f in KEY)
        require(pred["run_id"] == run_id and pred["case_id"] in by_case, "unregistered prediction")
        require(key not in predictions, "duplicate prediction key")
        if pred["raw_output_path"] is not None:
            path = Path(pred["raw_output_path"])
            raw = (run_dir / path).resolve()
            require(not path.is_absolute() and raw.is_relative_to(run_dir) and raw.is_file(),
                    f"raw output missing or outside this run: {path}")
        predictions[key] = pred
    firsts = {k: v for k, v in predictions.items() if v["attempt"] == 1}
    require(len(firsts) == 2 and {k[3] for k in firsts} == set(by_case), "each case requires a first attempt")

    target_keys = set()
    groups = {}
    for score in read_jsonl(run_dir / "scores.jsonl"):
        check("score", score)
        key = tuple(score[f] for f in KEY)
        require(key in predictions, "score does not refer to a prediction")
        skey = key + (score["metric_id"], score["target_id"])
        require(skey not in target_keys, "duplicate score")
        target_keys.add(skey)
        if score["status"] == "scored":
            require(0 <= score["numerator"] <= score["denominator"], "invalid binary check count")
            require(math.isclose(score["score"], ratio(score["numerator"], score["denominator"], score["unit"])),
                    "per-target score disagrees with its counts")
        if key in firsts:
            gkey = score["arm_id"], by_case[score["case_id"]]["stratum"], score["metric_id"]
            groups.setdefault(gkey, []).append(score)
    require(set(k[:len(KEY)] for k in target_keys) >= firsts.keys(), "missing first-attempt score")

    with (run_dir / "summary.csv").open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        require(reader.fieldnames == SUMMARY_FIELDS, "summary header disagrees with the protocol")
        seen = set()
        for line in reader:
            require(line["protocol_version"] == manifest["protocol_version"] and line["run_id"] == run_id
                    and line["exp_id"] == manifest["exp_id"], "summary run identity mismatch")
            gkey = tuple(line[f] for f in ("arm_id", "stratum", "metric_id"))
            require(gkey in groups and gkey not in seen, "unknown or duplicate summary group")
            seen.add(gkey)
            rows = groups[gkey]
            require({r["unit"] for r in rows} == {line["unit"]}, "mixed score units")
            counts = {"n_planned": 0, "n_attempted": 0, "n_completed": 0, "n_pending": 0, "n_failed": 0}
            for case_id in {r["case_id"] for r in rows}:
                relevant = [r for r in rows if r["case_id"] == case_id]
                pstatus = firsts[tuple(relevant[0][f] for f in KEY)]["status"]
                counts["n_planned"] += 1
                counts["n_attempted"] += int(pstatus not in {"not_run", "budget_blocked"})
                if pstatus in {"completed", "partial"} and all(r["status"] == "scored" for r in relevant):
                    counts["n_completed"] += 1
                elif pstatus in {"not_run", "budget_blocked"} or any(r["status"] == "awaiting_human" for r in relevant):
                    counts["n_pending"] += 1
                else:
                    counts["n_failed"] += 1
            require(all(int(line[name]) == n for name, n in counts.items()), f"{gkey}: wrong case counts")
            totals = {}
            for name in ("numerator", "denominator"):
                totals[name] = sum(r[name] for r in rows if r[name] is not None)
                require(math.isclose(float(line[name]), totals[name]), f"{gkey}: wrong {name}")
            if totals["denominator"]:
                value = ratio(totals["numerator"], totals["denominator"], line["unit"])
                require(math.isclose(float(line["value"]), value, abs_tol=1e-8), f"{gkey}: wrong summary value")
            else:
                require(line["value"] == "null", f"{gkey}: an undefined ratio must be null")
        require(seen == groups.keys(), "unreported score group")
    return {"run_id": run_id, "cases": len(cases), "predictions": len(predictions),
            "scores": len(target_keys), "summary_groups": len(groups), "requests": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(validate(args.run_dir), ensure_ascii=False))
    except (OSError, ValueError, ValidationError, KeyError) as exc:
        parser.exit(1, f"N00-pre validation failed: {exc}\n")
