"""Prepare N01 offline, then run calibration and the remaining paired cases separately."""
import argparse
import json
import os
import time
from pathlib import Path
from n01_methods import messages, normalize_response, rule_arm
from n01_online import BudgetStop, ServiceStop, MODEL, LIMITS, count_prompt, invoke
from protocol_guards import input_fingerprint, publish_json_once
from run_common import EXP, ROOT, PROTO, finish, hash_file, json_out, jsonl, now, read_rows, start

NFREEZE=EXP/"manifests/n01-v1"
NARMS=("N-L","N-H")
BASE_SCRIPTS=["n01_online.py","prepare_n01_tokenizer.py","protocol_guards.py","pilot_account.py","run_n01.py"]
MODEL_CONFIG={"provider":"SiliconFlow","model":MODEL,"stream":False,"enable_thinking":False,"temperature":0.2,"top_p":0.95,
    "limits":LIMITS,"read_timeout_s":120,"case_arm_deadline_s":300,"concurrency":1,"global_review":100000,"global_hard":190000}

def load(path):
    return json.loads(path.read_bytes())

def common_key(run, case, arm):
    return {"protocol_version":PROTO,"run_id":run.name,"exp_id":case["exp_id"],"case_id":case["case_id"],"arm_id":arm,"attempt":1}

def append_prediction(run, pred):
    dest=run/"predictions.jsonl"
    key=(pred["case_id"],pred["arm_id"],pred["attempt"])
    if any((r["case_id"],r["arm_id"],r["attempt"])==key for r in read_rows(dest)):
        raise ValueError("Duplicate condition: "+str(key))
    with dest.open("a",encoding="utf-8") as f:
        f.write(json.dumps(pred,ensure_ascii=False,allow_nan=False)+"\n")
        f.flush()
        os.fsync(f.fileno())

def verify_frozen(run):
    meta=load(run/"before_extraction.json")
    for path,sha in (meta["code_sha256"]|meta["frozen_sha256"]).items():
        if hash_file(ROOT/path)!=sha:
            raise RuntimeError("Changed frozen artifact: "+path)
    return meta

def stage_n():
    cfg=load(NFREEZE/"freeze.json")
    for rel,sha in cfg["files_sha256"].items():
        if hash_file(ROOT/rel)!=sha:
            raise RuntimeError("Frozen input mismatch: "+rel)
    run,m=start("N01-pilot",BASE_SCRIPTS+["fetch_n01.py","freeze_n01.py","n01_methods.py","report_n01.py"])
    cohort=read_rows(NFREEZE/"cases.jsonl")
    selected=cfg["calibration_case_ids"]
    order=selected+[c["case_id"] for c in cohort if c["case_id"] not in selected]
    m.update(model=MODEL,budget=MODEL_CONFIG,reference_version="n01-v1",dataset_version=cfg["dataset_revision"],
             registration="n01-v1", calibration_case_ids=selected,
             case_order=order,online_order={cid:list(NARMS if i%2==0 else NARMS[::-1]) for i,cid in enumerate(order)},
             frozen_sha256=cfg["files_sha256"]|{str((NFREEZE/"freeze.json").relative_to(ROOT)):hash_file(NFREEZE/"freeze.json")},
             commands=[".venv/bin/python -B local-experiments/src/run_n01.py prepare-n",
                       ".venv/bin/python -B local-experiments/src/run_n01.py calibration --n-run "+run.name+" --e-run <E-run>",
                       ".venv/bin/python -B local-experiments/src/run_n01.py remaining --n-run "+run.name,
                       ".venv/bin/python -B local-experiments/src/run_n01.py finish --n-run "+run.name],
             protocol_notes="Six native project rules applied to the displayed FinVerBench statements. N-L and N-H are one-call evaluation adapters. Notes on structural failures and calibration are fixed before inference.",
             calibration_gate="Review calls, usage, actual model mode and normalized responses of four selected N/E cases. Preserve individual schema/budget failures; suspend N01 expansion for any unresolved service/mode/usage incident or if neither N01 online arm supplies a valid response. Evidence retrieval limits are local to E00, and do not change the N01 prompts or cohorts.")
    for asset in [EXP/"schemas/n01-run.schema.json",EXP/"configs/siliconflow-pilot-v1.json"]:
        m["frozen_sha256"][str(asset.relative_to(ROOT))]=hash_file(asset)
    json_out(run/"before_extraction.json",m)
    jsonl(run/"cases.jsonl",cohort)
    jsonl(run/"requests.jsonl",[])
    jsonl(run/"predictions.jsonl",[])
    for c in cohort:
        visible=load(ROOT/c["visible_path"])
        start_t=time.monotonic()
        result=rule_arm(visible)
        out=run/"raw"/c["case_id"]/"N-E"
        out.mkdir(parents=True)
        json_out(out/"result.json",result)
        append_prediction(run,{**common_key(run,c,"N-E"),"status":"completed","error_code":None,"result":result["result"],
            "input_sha256":c["visible_sha256"],"evidence":result["result"]["evidence_ids"],"raw_output_path":str((out/"result.json").relative_to(run)),
            "elapsed_ms":round((time.monotonic()-start_t)*1000)})
        for arm in NARMS:
            work=EXP/"work"/run.name/c["case_id"]/arm
            work.mkdir(parents=True)
            msgs=messages(visible,arm,result if arm=="N-H" else None)
            json_out(work/"messages.json",{"messages":msgs,"counted_prompt_tokens":count_prompt(msgs),
                     "input_sha256":input_fingerprint(msgs)})
    print(run.name,flush=True)

def registered_run(name, exp):
    p=(EXP/"runs"/str(name)).resolve()
    if p.parent != EXP/"runs" or not p.is_dir() or not name.startswith(exp+"-"):
        raise ValueError("Invalid requested run")
    return p

def blocks(run,c,arm,code):
    return {**common_key(run,c,arm),"status":"not_run","error_code":code,"result":None,
        "input_sha256":None,"evidence":[],"raw_output_path":None,"elapsed_ms":None}

def measure_n(run,c,arm,api_key):
    saved=load(EXP/"work"/run.name/c["case_id"]/arm/"messages.json")
    msgs=saved["messages"]
    visible=load(ROOT/c["visible_path"])
    current=messages(visible,arm,load(run/"raw"/c["case_id"]/"N-E/result.json") if arm=="N-H" else None)
    if msgs!=current or input_fingerprint(msgs)!=saved["input_sha256"]:
        raise ValueError("Prepared messages changed")
    key=common_key(run,c,arm)
    pred={**blocks(run,c,arm,None),"input_sha256":saved["input_sha256"]}
    t=time.monotonic()
    stop=None
    try:
        response=invoke(run,key,msgs,api_key,deadline=t+300)
        raw=run/"online_raw"/c["case_id"]/arm/"step-1/response.json"
        pred["raw_output_path"]=str(raw.relative_to(run))
        pred["result"]=normalize_response(response["choices"][0]["message"]["content"],visible)
        pred.update(status="completed",evidence=pred["result"]["evidence_ids"])
    except BudgetStop as e:
        pred.update(status="budget_blocked",error_code=e.code)
        if e.code!="input_limit":
            stop=e.code
    except ServiceStop as e:
        pred.update(status="timeout" if "timeout" in e.code.lower() else ("failed" if e.sent else "not_run"),error_code=e.code)
        raw=run/"online_raw"/c["case_id"]/arm/"step-1/response.json"
        if raw.exists():
            pred["raw_output_path"]=str(raw.relative_to(run))
        stop=e.code
    except (ValueError,IndexError,KeyError,TypeError) as exc:
        pred.update(status="invalid_output",error_code="response_schema",parse_detail=str(exc)[:200])
    pred["elapsed_ms"]=round((time.monotonic()-t)*1000)
    append_prediction(run,pred)
    print(c["case_id"],arm,pred["status"],pred["error_code"],flush=True)
    return stop

def run_cases(run,ids,api_key):
    m=verify_frozen(run)
    cohort={c["case_id"]:c for c in read_rows(run/"cases.jsonl")}
    existing={(p["case_id"],p["arm_id"]) for p in read_rows(run/"predictions.jsonl")}
    for cid in ids:
        for arm in m["online_order"][cid]:
            if (cid,arm) in existing:
                continue
            stop=measure_n(run,cohort[cid],arm,api_key)
            if stop:
                return stop
    return None

def fill_pending(run,reason):
    meta=load(run/"before_extraction.json")
    cohort={c["case_id"]:c for c in read_rows(run/"cases.jsonl")}
    present={(p["case_id"],p["arm_id"]) for p in read_rows(run/"predictions.jsonl")}
    for cid in meta["case_order"]:
        for arm in meta["online_order"][cid]:
            if (cid,arm) not in present:
                append_prediction(run,blocks(run,cohort[cid],arm,reason))

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("phase",choices=["prepare-n","prepare-e","calibration","remaining","finish"])
    cli.add_argument("--n-run")
    cli.add_argument("--e-run")
    args=cli.parse_args()
    if args.phase=="prepare-n":
        stage_n()
        return
    from run_e_calibration import stage_e, execute_e, finish_e
    if args.phase=="prepare-e":
        stage_e()
        return
    n=registered_run(args.n_run,"N01-pilot")
    m=verify_frozen(n)
    if args.phase=="finish":
        from report_n01 import summarize, validate
        gate=load(n/"calibration.json")
        fill_pending(n,gate.get("stop_reason") or "remaining_run_held")
        summarize(n)
        m.update(calibration=gate, resource_ledger="requests.jsonl", completed_online_phase=(n/"remaining.json").exists())
        from jsonschema import Draft202012Validator
        schema=load(EXP/"schemas/n01-run.schema.json")
        for name,kind in (("cases","case"),("predictions","prediction"),("requests","request"),("scores","score")):
            validator=Draft202012Validator({**schema,"$ref":"#/$defs/"+kind})
            for row in read_rows(n/(name+".jsonl")):
                validator.validate(row)
        finish(n,m)
        print(validate(n))
        return
    from pilot_account import credential, check_model
    api_key=credential()
    availability=check_model(api_key)
    if args.phase=="calibration":
        e=registered_run(args.e_run,"E00-pilot")
        if (n/"calibration.json").exists():
            raise FileExistsError("This calibration was recorded")
        stop=run_cases(n,m["calibration_case_ids"],api_key)
        if not stop:
            stop=execute_e(e,api_key)
        finish_e(e,stop)
        pred=[p for p in read_rows(n/"predictions.jsonl") if p["arm_id"] in NARMS]
        if not stop and not all(any(p["arm_id"]==a and p["status"]=="completed" for p in pred) for a in NARMS):
            stop="n01_calibration_incomplete"
        events=read_rows(n/"requests.jsonl")+read_rows(e/"requests.jsonl")
        settled=[x for x in events if x["event_type"]=="settled"]
        flags=[x["request_id"] for x in events if x.get("contract_violations") or x["event_type"]=="usage_unknown"]
        gate={"created_at":now(),"model_registry":availability,"n_case_ids":m["calibration_case_ids"],"e_run":e.name,
              "stop_reason":stop,"proceed_n01":not stop and not flags,"flagged_requests":flags,"settled_requests":len(settled),
              "structure_by_case_arm":[[p["case_id"],p["arm_id"],p["status"],p["error_code"]] for p in pred+read_rows(e/"predictions.jsonl")],
              "usage_tokens":sum(x["usage"]["total_tokens"] for x in settled),
              "hosted_minus_local_prompt":[x.get("hosted_minus_local_prompt") for x in settled]}
        json_out(n/"calibration.json",gate)
        print(json.dumps(gate,ensure_ascii=False),flush=True)
    elif args.phase=="remaining":
        gate=load(n/"calibration.json")
        if not gate["proceed_n01"]:
            raise RuntimeError("Calibration gate paused: "+str(gate["stop_reason"]))
        stop=run_cases(n,[c for c in m["case_order"] if c not in m["calibration_case_ids"]],api_key)
        if stop:
            fill_pending(n,stop)
        json_out(n/"remaining.json",{"stopped":bool(stop),"reason":stop,"recorded_at":now()})

if __name__=="__main__":
    main()
