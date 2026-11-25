"""Read-only validation of R00 artifacts, denominators and macro/micro averages."""
import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from jsonschema import Draft202012Validator
from run_common import CSV_COLS, EXP, ROOT, hash_file
from validate_preflight import read_json, read_jsonl, require

def validate(run):
    run = Path(run).resolve()
    schema = read_json(EXP/"schemas/r00.schema.json")
    Draft202012Validator.check_schema(schema)
    def check(kind, data):
        Draft202012Validator({**schema,"$ref":"#/$defs/"+kind}).validate(data)
    manifest = read_json(run/"manifest.json")
    check("run",manifest)
    require(manifest["tree_preserved"] and manifest["git_before"] == manifest["git_after"],"tree changed")
    require(manifest["protocol_sha256"] == hash_file(ROOT/"实验测试规约.md"),"protocol digest mismatch")
    for name, digest in (manifest["code_sha256"] | manifest["frozen_sha256"]).items():
        require(hash_file(ROOT/name) == digest,"Frozen code/data mismatch: "+name)
    require((run/"requests.jsonl").read_bytes() == b"", "nonempty offline request ledger")
    require(run.name in (run/"report.md").read_text(), "unidentified report")
    cases = read_jsonl(run/"cases.jsonl")
    require(len(cases)==len({c["issuer_id"] for c in cases})==4, "expected four unique dev issuers")
    by_case = {}
    for case in cases:
        check("case",case)
        require(hash_file(ROOT/case["pdf_path"])==case["pdf_sha256"],"PDF mismatch")
        by_case[case["case_id"]] = case
    ref = read_jsonl(ROOT/manifest["reference_version"])
    truth = {(f["case_id"],f["statement"]+"/"+f["concept"]): f for f in ref}
    require(len(truth)==len(ref),"reference target IDs collide")
    targets = Counter(f["case_id"] for f in ref)
    require(set(targets)==set(by_case),"missing company reference")
    preds = read_jsonl(run/"predictions.jsonl")
    pairs = {}
    for pred in preds:
        check("pred",pred)
        key = (pred["case_id"],pred["arm_id"])
        require(pred["run_id"]==run.name and key not in pairs,"duplicate/wrong run")
        require(pred["input_sha256"]==by_case[key[0]]["pdf_sha256"],"mismatched input")
        if pred["raw_output_path"]:
            p = (run/pred["raw_output_path"]).resolve()
            require(p.is_relative_to(run),"raw file outside run")
            raw = read_json(p)
            require(raw["model_calls"]==0 and raw["input_sha256"]==pred["input_sha256"],"raw identity")
            require(raw["fields"]==pred["result"],"raw fields differ from prediction")
            if raw["raw_output"]:
                native = p.parent / raw["raw_output"]
                require(hash_file(native)==hash_file(ROOT/pred["native_work_directory"]/raw["raw_output"]),"native hash")
        pairs[key]=pred
    require(set(pairs)=={(k,a) for k in by_case for a in ("R-U","R-P")},"incomplete paired run")
    scores = read_jsonl(run/"scores.jsonl")
    counts, unique = defaultdict(list), set()
    for row in scores:
        check("score",row)
        k = (row["case_id"],row["arm_id"],row["metric_id"])
        require((*k,row["target_id"]) not in unique and row["run_id"]==run.name,"duplicate/mismatched score")
        unique.add((*k,row["target_id"]))
        require(row["numerator"]==row["score"] and row["score"] in (0,1) and row["denominator"]==1,"target metric")
        gold = truth[k[0],row["target_id"]]
        pred = pairs[k[:2]]
        candidates = [f for f in pred["result"] if f["statement"]==gold["statement"] and f["concept"]==gold["concept"]]
        if pred["status"] not in {"completed","partial"}:
            candidates = []
        # Both read_r00 exporters normalize currency amounts to base units before saving.
        # Only their actual exported numeric fields, including zero, count as observed.
        numeric = [f for f in candidates if f["value"] is not None and Decimal(f["value"]).is_finite()]
        matching = {Decimal(f["value"]) for f in numeric if all(f[i]==gold[i] for i in ("period","scope","currency","unit"))}
        expected = bool(numeric) if k[2]=="numeric_coverage" else matching=={Decimal(gold["value_base"])}
        require(row["score"]==int(expected),"recomputed field score differs "+str(k)+(row["target_id"]))
        require(row["reference_version"]==manifest["reference_sha256"],"reference identity mismatch")
        counts[k].append(row["score"])
    metrics = {"strict_accuracy","numeric_coverage"}
    require(set(counts)=={(*pair,m) for pair in pairs for m in metrics},"missing score group")
    for (cid,_arm,_metric), values in counts.items():
        require(len(values)==targets[cid],"unexpected denominator")
    with (run/"summary.csv").open(newline="") as f:
        rows = csv.DictReader(f)
        require(rows.fieldnames==CSV_COLS,"summary header")
        seen = set()
        for row in rows:
            arm, metric, stratum = row["arm_id"], row["metric_id"], row["stratum"]
            k=(arm, metric, stratum)
            require(k not in seen and row["run_id"]==run.name,"duplicate summary")
            seen.add(k)
            companies = list(by_case) if stratum in {"all","company_macro"} else [stratum]
            lists = [counts[(c,arm,metric)] for c in companies]
            if stratum=="company_macro":
                n, d = sum(sum(vals)/len(vals) for vals in lists), len(lists)
            else:
                n, d = sum(map(sum,lists)), sum(map(len,lists))
            for col,val in [("numerator",n),("denominator",d),("value",n/d)]:
                require(math.isclose(float(row[col]),val,rel_tol=1e-9,abs_tol=1e-11),"wrong summary "+str(k))
            require(int(row["n_planned"]) == len(companies) and
                    sum(int(row[i]) for i in ("n_completed","n_failed","n_pending"))==len(companies),"case totals")
        require(seen == {(a,m,s) for a in ("R-P","R-U") for m in metrics for s in [*by_case,"all","company_macro"]},
                "missing summary strata")
    require(len(read_jsonl(run/"diffs.jsonl"))==len(ref),"missing paired field differences")
    return {"run_id":run.name,"cases":len(cases),"pairs":len(pairs),"reference_targets":len(ref),"scores":len(scores),
            "summary_rows":len(seen),"requests":0}
if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir",type=Path,required=True)
    print(json.dumps(validate(parser.parse_args().run_dir)))
