"""Cross-check hosted charge totals for the N01 run and its linked E00 calibration."""
import argparse
import json
from collections import Counter
from pathlib import Path
from n01_online import LIMITS,count_prompt
from run_common import EXP,ROOT,hash_file,read_rows
from protocol_guards import input_fingerprint

def calculate(run):
    per_call={}
    all_tokens=Counter()
    for row in read_rows(run/"requests.jsonl"):
        rid=row["request_id"]
        if row["event_type"]=="reserved":
            if rid in per_call:
                raise ValueError("Repeated reservation")
            per_call[rid]=row
            continue
        old=per_call[rid]
        if old["event_type"]!="reserved":
            raise ValueError("Unexpected settlement")
        per_call[rid]=row
        if row["event_type"]=="usage_unknown":
            continue
        body=json.loads((run/row["request_path"]).read_bytes())
        native=json.loads((run/row["response_path"]).read_bytes())
        usage=native["usage"]
        counted=count_prompt(body["messages"])
        if (row["usage"]!=usage or input_fingerprint(body)!=row["input_sha256"]
            or row["model"]!=native["model"] or counted!=row["counted_prompt_tokens"]
            or body.get("enable_thinking") is not False or row["contract_violations"]
            or any(row[k]!=old[k] for k in ("case_id","arm_id","step","input_sha256","reservation"))
            or row["hosted_minus_local_prompt"]!=usage["prompt_tokens"]-counted
            or usage["total_tokens"]!=usage["prompt_tokens"]+usage["completion_tokens"]
            or usage["prompt_tokens"]>LIMITS[row["arm_id"]][0] or usage["completion_tokens"]>LIMITS[row["arm_id"]][1]):
            raise ValueError("Provider raw response and budget disagree: "+rid)
        for key in ("prompt_tokens","completion_tokens","total_tokens"):
            all_tokens[key]+=usage[key]
    unclosed=[r for r in per_call.values() if r["event_type"]!="settled"]
    return {"requests":len(per_call),"settled":len(per_call)-len(unclosed),
            **all_tokens,"unknown_held":sum(r["reservation"]["total_tokens"] for r in unclosed)}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n-run",type=Path,required=True)
    n=parser.parse_args().n_run.resolve()
    if n.parent!=EXP/"runs": raise ValueError("Expected a local pilot run")
    e=EXP/"runs"/json.loads((n/"calibration.json").read_bytes())["e_run"]
    data={p.name:calculate(p) for p in (n,e)}
    data["combined"]={k:sum(row.get(k,0) for row in data.values()) for k in ("requests","settled","prompt_tokens","completion_tokens","total_tokens","unknown_held")}
    print(json.dumps(data,indent=2))
