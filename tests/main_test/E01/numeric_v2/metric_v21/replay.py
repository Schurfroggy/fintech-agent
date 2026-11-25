"""Offline metric refinement from unchanged raw dev outputs; zero model calls."""
import csv
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dev_common import *
import contract_v2_1 as contract
import metrics_v2_1 as metrics

DEST = Path(__file__).resolve().parent


def main():
    run = ROOT / json.loads((HERE / "active-run.json").read_text())["run_dir"]
    assert (run / "manifest.json").exists()
    before = {str(p.relative_to(ROOT)): digest(p) for p in run.rglob("*") if p.is_file()}
    cases = {c["case_id"]: c for c in rows(run / "cases.jsonl")}
    refs = {r["case_id"]: r for r in rows(run / "reference/labels.jsonl")}
    pp, checks = [], []
    for original in rows(run / "predictions.jsonl"):
        p = dict(original)
        if original["assessment"] is not None:
            c = cases[p["case_id"]]
            visible = json.loads((ROOT / c["visible_path"]).read_text())
            trace = json.loads((run / p["trace_path"]).read_text())
            final = trace["steps"][-1]
            raw_path = run / "online_raw" / p["case_id"] / p["arm_id"] / f'step-{final["step"]}/response.json'
            raw = json.loads(raw_path.read_text())
            p["assessment"] = contract.assess(raw["choices"][0]["message"]["content"], final["shown_ids"], visible, c["kind"])
            for k in ("label", "json_valid", "schema_valid", "source_valid", "contract_valid"):
                assert p["assessment"][k] == original["assessment"][k], (p["case_id"], k)
            checks.append({"case_id": p["case_id"], "arm_id": p["arm_id"], "label_and_joint_unchanged": True,
                           "arithmetic_metric_changed": p["assessment"]["calculation_valid"] != original["assessment"]["calculation_valid"]})
        pp.append(p)
    scores = [metrics.score(p, refs[p["case_id"]]) for p in pp]
    groups = metrics.aggregate(scores)
    jsonl(DEST / "assessments.jsonl", pp)
    jsonl(DEST / "scores.jsonl", scores)
    with (DEST / "summary.csv").open("x", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(groups[0]))
        w.writeheader()
        w.writerows(groups)
    result = {"version": contract.VERSION, "role": "development metric refinement, raw responses unchanged",
              "source_run": run.name, "groups": groups, "cases": 12, "conditions": 24,
              "new_model_calls": 0, "source_run_tokens": sum(p["tokens"] for p in pp),
              "label_and_joint_unchanged": True, "checks": checks, "second_batch_started": False}
    dump(DEST / "results.json", result)
    assert all(digest(ROOT / p) == h for p, h in before.items())
    dump(DEST / "verification.json", {"run_files_checked": len(before), "changed": [], "label_and_joint_unchanged": True,
         "source_sha256": before, "code_sha256": {p.name: digest(p) for p in DEST.glob("*.py")}, "new_model_calls": 0})
    for g in groups:
        if g["kind"] == "all":
            print(json.dumps(g))


if __name__ == "__main__":
    main()
