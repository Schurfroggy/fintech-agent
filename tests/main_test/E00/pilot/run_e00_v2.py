"""Preregister, calibrate and execute FinDVer E00 v2 in the local experiment area."""
import argparse
import fcntl
import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from e00_calibration import VISIBLE
from e00_v2_methods import answer_messages,decode_answer,decode_selection,fixed_messages,selector_messages
from e00_v2_online import BudgetStop,CONFIG_VERSION,LIMITS,ServiceStop,budget_snapshot,invoke
from n01_online import MODEL,check_model,count_prompt
from pilot_account import credential
from protocol_guards import input_fingerprint,publish_json_once
from run_common import EXP,ROOT,PROTO,hash_file,json_out,jsonl,now,read_rows,start
from run_n01 import append_prediction,verify_frozen

PRIOR="E00-pilot-20261124T110555067498Z"
ARMS=("E-F1","E-A1")
SCRIPTS=["run_e00_v2.py","e00_v2_methods.py","e00_v2_online.py","e00_calibration.py","n01_online.py",
         "run_n01.py","pilot_account.py","protocol_guards.py","prepare_n01_tokenizer.py","report_e00_v2.py","e00_review_packet.py"]

def load(path):
    return json.loads(path.read_bytes())

def write_once(path,payload):
    if path.exists():
        if load(path)!=payload:
            raise ValueError("Saved artifact disagrees: "+str(path))
        return
    publish_json_once(path,payload)

def visible(case):
    path=ROOT/case["visible_path"]
    if hash_file(path)!=case["visible_sha256"]:
        raise ValueError("Changed input table")
    return load(path)

def case_key(run,meta,cid,arm):
    return {"protocol_version":PROTO,"run_id":run.name,"exp_id":"E00-pilot","case_id":cid,
            "arm_id":arm,"attempt":2 if cid in meta["calibration_case_ids"] else 1}

def paired_order(meta):
    return [(cid,arm) for cid in meta["case_order"] for arm in meta["online_order"][cid]]

def prepare():
    cfg=load(VISIBLE/"freeze.json")
    frozen=dict(cfg["files_sha256"])
    for name,digest in frozen.items():
        if hash_file(ROOT/name)!=digest:
            raise ValueError("Data freeze mismatch: "+name)
    for path in (VISIBLE/"freeze.json",EXP/"configs/siliconflow-pilot-v1.json",EXP/"schemas/e00-v2.schema.json"):
        frozen[str(path.relative_to(ROOT))]=hash_file(path)
    old_run=EXP/"runs"/PRIOR
    old_preds=read_rows(old_run/"predictions.jsonl")
    cohort=read_rows(VISIBLE/"cases.jsonl")
    first=cfg["calibration_case_ids"]
    if len(cohort)!=8 or {(p["case_id"],p["arm_id"]) for p in old_preds}!={(c,a) for c in first for a in ARMS}:
        raise ValueError("Unexpected predecessor or official cohort")
    for path in (old_run/"requests.jsonl",old_run/"manifest.json",old_run/"predictions.jsonl"):
        frozen[str(path.relative_to(ROOT))]=hash_file(path)
    order=first+[q["case_id"] for q in cohort if q["case_id"] not in first]
    work_inputs={}
    profiles={}
    for case in cohort:
        cid=case["case_id"]
        v=visible(case)
        profiles[cid]={}
        for arm in ARMS:
            msgs,ids=(fixed_messages if arm=="E-F1" else selector_messages)(v)
            count=count_prompt(msgs)
            cap=LIMITS[arm][0]
            if count+64>cap:
                raise ValueError(f"First step cannot fit the newly registered complete-input limit: {cid}/{arm}")
            work_inputs[cid,arm]={"messages":msgs,"source_ids":ids,"input_sha256":input_fingerprint(msgs),
                                  "counted_prompt_tokens":count}
            profiles[cid][arm]={"step1_tokens":count,"v2_input_limit":cap,"template_headroom":64,
                                 "v1_limit":3000 if arm=="E-F1" else 3500,
                                 "would_block_under_v1_limit":count+64>(3000 if arm=="E-F1" else 3500)}
    snap=budget_snapshot(EXP/"runs")
    if snap["unknown_or_in_flight"] or snap["requests_left"]<24:
        raise ValueError("The planned 8 paired cases require 24 base request slots")
    for f in SCRIPTS:
        if not (EXP/"src"/f).is_file():
            raise ValueError("Complete the registered entry point before prepare: "+f)
    run,m=start("E00-pilot",SCRIPTS)
    m.update(method_version=CONFIG_VERSION,dataset_version=cfg["dataset_revision"],reference_version="e00-v1",
             previous_run_id=PRIOR,model=MODEL,calibration_case_ids=first,case_order=order,
             online_order={cid:list(ARMS if i%2==0 else ARMS[::-1]) for i,cid in enumerate(order)},
             frozen_sha256=frozen,prompts="e00_v2_methods.py; byte-identical evidence and candidate index from e00-v1",
             budget={"per_arm_limits":LIMITS,"max_optional_third_calls":2,"combined_request_cap":48,
                     "combined_e00_cap":32,"soft_tokens":100000,"hard_tokens":190000,"starting_ledger":snap,
                     "max_new_requests":26,"step1_counts":profiles,"overhead_headroom":64,
                     "base_call_order":"Alternate methods within each company; eight fixed calls and eight two-step E-A1, plus at most two optional third calls in execution order.",
                     "generation_controls":{"stream":False,"enable_thinking":False,"temperature":0.2,
                                            "top_p":0.95,"max_tokens":384,"response_format":{"type":"json_object"}}},
             old_limit_sensitivity="Use v2 messages with the previous E-F1 3000+output384 envelope; mark each full prompt when counted tokens + 64 > 3000. The same eight cases remain in the denominator.",
             calibration_gate="Use response validity only. Require at least one parseable result per arm on the two frozen calibration cases, valid service model/mode/usage and no held charges. Individual truncation/schema failures stay scored in the denominator. No use of reference labels or outcomes to choose cases.",
             commands=[".venv/bin/python -B local-experiments/src/run_e00_v2.py prepare",
                       f".venv/bin/python -B local-experiments/src/run_e00_v2.py calibration --run {run.name}",
                       f".venv/bin/python -B local-experiments/src/run_e00_v2.py remaining --run {run.name}"])
    # Budget after the revision. Later E-A1 context depends on its selected sources;
    # cap and reserve those requests before dispatch. Inputs/outputs are separate.
    m["budget"]["preregistered_upper_tokens"]={
        "v2_only_cap_based":8*(6500+384)+18*(3500+384),
        "global_with_starting_ledger":snap["tokens_used_or_held"]+8*(6500+384)+18*(3500+384),
        "tight_bound_known_first_inputs":sum(v["counted_prompt_tokens"]+64+384 for v in work_inputs.values())+10*(3500+384)}
    json_out(run/"before_extraction.json",m)
    jsonl(run/"cases.jsonl",cohort)
    jsonl(run/"predictions.jsonl",[])
    jsonl(run/"requests.jsonl",[])
    for (cid,arm),data in work_inputs.items():
        w=EXP/"work"/run.name/cid/arm
        w.mkdir(parents=True)
        json_out(w/"step-1-input.json",data)
    print(run.name,flush=True)
    return run

def finish_instruction(run,cid,arm,step):
    """Reserve the two-step base for later cases before offering two optional third calls."""
    if step==2:
        return True
    path=EXP/"work"/run.name/cid/arm/"step-2-policy.json"
    if path.is_file():
        return load(path)["final_only"]
    last={e["request_id"]:e for e in read_rows(run/"requests.jsonl")}
    used=sum(e["step"]==3 for e in last.values())
    final=used>=2
    json_out(path,{"final_only":final,"optional_third_requests_already_used":used})
    return final

def condition(run,registered,case,arm,api_key):
    cid=case["case_id"]
    key=case_key(run,registered,cid,arm)
    w=EXP/"work"/run.name/cid/arm
    v=visible(case)
    msgs,catalog=(fixed_messages if arm=="E-F1" else selector_messages)(v)
    initial=load(w/"step-1-input.json")
    if initial["messages"]!=msgs or initial["source_ids"]!=catalog:
        raise ValueError("Changed registered first step")
    shown=list(catalog) if arm=="E-F1" else []
    pred={**key,"method_version":CONFIG_VERSION,"previous_run_id":PRIOR if key["attempt"]==2 else None,
          "input_sha256":initial["input_sha256"],"result":None,"evidence":[],"status":"not_run","error_code":None}
    trace=[]
    start_t=time.monotonic()
    mark=w/"condition-start.json"
    if not mark.exists():
        json_out(mark,{"started_at":now()})
    dt=datetime.fromisoformat(load(mark)["started_at"])
    elapsed=(datetime.now(timezone.utc)-dt).total_seconds()
    deadline=start_t+300-max(0,elapsed)
    stop=None
    final_only=False
    try:
        for step in range(1,LIMITS[arm][2]+1):
            count=count_prompt(msgs)
            record={"step":step,"input_sha256":input_fingerprint(msgs),"counted_prompt_tokens":count,
                    "full_source_ids":list(shown),"catalogue_ids":list(catalog),"status":"planned"}
            trace.append(record)
            if step>1:
                write_once(w/f"step-{step}-input.json",{"messages":msgs,**record})
            result=invoke(run,key,msgs,api_key,registered,step,deadline)
            record.update(status="received",response_id=result.get("id"))
            try:
                choice=result["choices"][0]
                record["finish_reason"]=choice.get("finish_reason")
                reply=choice["message"]["content"]
                if arm=="E-A1" and step==1:
                    opened=decode_selection(reply,catalog)
                else:
                    remaining=[x for x in catalog if x not in shown] if arm=="E-A1" and step==2 and not final_only else []
                    answer=decode_answer(reply,shown,remaining)
                    if "request_ids" not in answer:
                        pred.update(result=answer,status="completed",evidence=answer["evidence_ids"])
                        break
                    opened=answer["request_ids"]
            except (ValueError,IndexError,KeyError,TypeError) as exc:
                reason="response_truncated" if record.get("finish_reason")=="length" else "response_schema"
                pred.update(status="invalid_output",error_code=reason,parse_detail=str(exc)[:200])
                break
            record["opened_ids"]=opened
            shown.extend(opened)
            final_only=finish_instruction(run,cid,arm,step)
            msgs=answer_messages(v,msgs,reply,opened,final=final_only)
    except BudgetStop as exc:
        pred.update(status="budget_blocked",error_code=exc.code)
        if exc.code not in {"input_limit","case_wall_clock_before_dispatch"}:
            stop=exc.code
    except ServiceStop as exc:
        pred.update(status="timeout" if "timeout" in exc.code.lower() else ("failed" if exc.sent else "not_run"),
                    error_code=exc.code)
        stop=exc.code
    if pred["status"]=="not_run" and not pred["error_code"]:
        raise ValueError("No terminal status")
    dest=run/"raw"/cid/arm/"trace.json"
    dest.parent.mkdir(parents=True,exist_ok=True)
    raw={"case_id":cid,"arm_id":arm,"method_version":CONFIG_VERSION,"attempt":key["attempt"],"steps":trace,
         "status":pred["status"],"error_code":pred["error_code"],"source_sha256":case["source_sha256"]}
    write_once(dest,raw)
    pred.update(raw_output_path=str(dest.relative_to(run)),elapsed_ms=round((max(0,elapsed)+time.monotonic()-start_t)*1000))
    append_prediction(run,pred)
    print(cid,arm,pred["status"],pred["error_code"],flush=True)
    return stop

@contextmanager
def driver_lock(run):
    with (run/".driver.lock").open("a") as file:
        fcntl.flock(file,fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(file,fcntl.LOCK_UN)

def record_unsent(run,meta,planned,reason):
    completed={(p["case_id"],p["arm_id"]) for p in read_rows(run/"predictions.jsonl")}
    for cid,arm in planned:
        if (cid,arm) in completed:
            continue
        key=case_key(run,meta,cid,arm)
        append_prediction(run,{**key,"method_version":CONFIG_VERSION,"previous_run_id":PRIOR if key["attempt"]==2 else None,
             "status":"not_run","error_code":reason,"input_sha256":None,"result":None,
             "evidence":[],"raw_output_path":None,"elapsed_ms":None})

def execute(run,phase):
    with driver_lock(run):
        meta=verify_frozen(run)
        if meta["method_version"]!=CONFIG_VERSION or meta["previous_run_id"]!=PRIOR:
            raise ValueError("Expected E00 v2 registered run")
        marker=run/(phase+".json")
        if marker.exists():
            print(json.dumps(load(marker)),flush=True)
            return
        order=paired_order(meta)
        selected=[k for k in order if k[0] in meta["calibration_case_ids"]]
        stage=selected if phase=="calibration" else [k for k in order if k not in selected]
        prior_gate=None if phase=="calibration" else load(run/"calibration.json")
        stop=prior_gate["stop_reason"] if prior_gate and not prior_gate["proceed"] else None
        registry=None
        existing={(p["case_id"],p["arm_id"]):p for p in read_rows(run/"predictions.jsonl")}
        cohort={p["case_id"]:p for p in read_rows(run/"cases.jsonl")}
        # A service incident remains a stop even on process restart after recording a prediction.
        if not stop:
            for pair in stage:
                p=existing.get(pair)
                if p and p["status"] in {"timeout","failed"}:
                    stop=p["error_code"]
        if not stop:
            try:
                api_key=credential()
                registry=check_model(api_key)
                for cid,arm in stage:
                    if (cid,arm) not in existing:
                        stop=condition(run,meta,cohort[cid],arm,api_key)
                    if stop:
                        break
            except ServiceStop as exc:
                stop=exc.code
        if stop:
            record_unsent(run,meta,stage,stop)
        preds=[p for p in read_rows(run/"predictions.jsonl") if (p["case_id"],p["arm_id"]) in stage]
        if len(preds)!=len(stage):
            raise ValueError("Incomplete registered phase")
        if phase=="calibration" and not stop:
            if not all(any(p["arm_id"]==a and p["status"]=="completed" for p in preds) for a in ARMS):
                stop="no_structured_calibration_output_for_arm"
        snap=budget_snapshot(run.parent)
        if snap["unknown_or_in_flight"]:
            stop=stop or "unsettled_usage"
        decision={"phase":phase,"time":now(),"stop_reason":stop,"proceed":not stop,"registry":registry,
                  "ledger":snap,"case_arm_status":[[p["case_id"],p["arm_id"],p["status"],p["error_code"]] for p in preds]}
        json_out(marker,decision)
        print(json.dumps(decision),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase",choices=["prepare","calibration","remaining"])
    p.add_argument("--run")
    args=p.parse_args()
    if args.phase=="prepare":
        prepare()
        return
    run=(EXP/"runs"/str(args.run)).resolve()
    if run.parent!=EXP/"runs" or not run.is_dir() or not run.name.startswith("E00-pilot-"):
        p.error("Invalid E00 run")
    execute(run,args.phase)

if __name__=="__main__":
    main()
