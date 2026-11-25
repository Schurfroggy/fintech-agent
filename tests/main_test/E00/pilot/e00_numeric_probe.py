"""One post-hoc E00 numeric-contract probe; original pilot scores remain fixed."""
import argparse
import csv
import importlib.util
import time

import e00_v2_online as transport
from e00_calibration import REFERENCE,evidence
from e00_v2_methods import fixed_messages as v2_messages
from n01_online import MODEL, BudgetStop, ServiceStop, check_model, count_prompt
from pilot_account import credential
from protocol_guards import input_fingerprint
from run_common import EXP,ROOT,PROTO,finish,hash_file,json_out,jsonl,now,read_rows,start,summary_out
from run_e00_v2 import PRIOR,driver_lock,load,visible
from run_n01 import verify_frozen

CID="numeric-val-113"
ARM="E-F1"
VERSION="e00-posthoc-numeric-contract-v1"
SRC=EXP/"src"
SCRIPTS=["e00_numeric_probe.py","e00_numeric_contract.py","e00_v2_online.py","n01_online.py",
         "pilot_account.py","e00_v2_methods.py","e00_calibration.py","prepare_n01_tokenizer.py",
         "run_e00_v2.py","run_n01.py","protocol_guards.py"]

def probe_lineage(key,registration,history):
    if (key["exp_id"],key["case_id"],key["arm_id"],key["attempt"]) != ("E00-pilot",CID,ARM,3):
        raise ValueError("This revision permits exactly one registered case/arm/attempt")
    if (len(registration["prior_run_ids"])!=2 or registration["prior_run_ids"][0]!=PRIOR or
            registration["prior_run_ids"][1]!=registration["previous_run_id"] or
            len(set(registration["prior_run_ids"]))!=2):
        raise ValueError("The two prior formal runs must be distinct and fixed")
    seen=[e for e in history if (e["exp_id"],e["case_id"],e["arm_id"])==("E00-pilot",CID,ARM)]
    previous={run_id:attempt for attempt,run_id in enumerate(registration["prior_run_ids"],1)}
    foreign=[e for e in seen if e["run_id"]!=key["run_id"]]
    if (len(foreign)!=2 or {e["run_id"] for e in foreign}!=set(previous) or
        any(e["attempt"]!=previous[e["run_id"]] or e["step"]!=1 or e["event_type"]!="settled"
            or e["request_id"]!=registration["prior_request_ids"][e["run_id"]] for e in foreign)):
        raise BudgetStop("prior_attempt_lineage_or_duplicate")
    own=[e for e in seen if e["run_id"]==key["run_id"]]
    if len(own)>1 or any(e["method_version"]!=VERSION or e["attempt"]!=3 or e["step"]!=1 for e in own):
        raise BudgetStop("invalid_probe_history")
    return own

class LineageEvents:
    """Add the explicit two-run chain to both v2 transport events."""
    def __init__(self,registered):
        self.registered=registered
    def __getattr__(self,name):
        return getattr(transport.old,name)
    def _append(self,path,event):
        transport.old._append(path,event|{"previous_run_id":self.registered["previous_run_id"],
                              "prior_run_ids":self.registered["prior_run_ids"]})

def numeric_transport(registered):
    # A private module instance keeps the frozen v2 code unchanged. Only revision
    # identity, prior-attempt policy and lineage metadata vary; token counting,
    # all-version budget lock/caps, reservation and HTTP settlement are identical.
    spec=importlib.util.spec_from_file_location("_numeric_probe_http",SRC/"e00_v2_online.py")
    engine=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    engine.CONFIG_VERSION=VERSION
    engine.check_attempt=probe_lineage
    engine.old=LineageEvents(registered)
    return engine

def registered_run(name):
    r=(EXP/"runs"/str(name)).resolve()
    if r.parent!=EXP/"runs" or not r.name.startswith("E00-pilot-") or not r.is_dir():
        raise ValueError("Invalid E00 run directory")
    return r

def prior_records(v2):
    frozen=verify_frozen(v2)
    if frozen.get("method_version")!="e00-v2" or frozen["previous_run_id"]!=PRIOR:
        raise ValueError("Specify the complete registered E00 v2 run")
    if not (v2/"manifest.json").exists() or not (v2/"report.md").exists():
        raise ValueError("Complete and score the eight-case E00 v2 pilot before the post-hoc probe")
    cohort=read_rows(v2/"cases.jsonl")
    predictions=read_rows(v2/"predictions.jsonl")
    pairs={(p["case_id"],p["arm_id"]) for p in predictions}
    if len({c["case_id"] for c in cohort})!=8 or len(predictions)!=16 or pairs!={(c["case_id"],a) for c in cohort for a in ("E-F1","E-A1")}:
        raise ValueError("The v2 report does not cover all sixteen paired conditions")
    case=next(c for c in cohort if c["case_id"]==CID)
    ids={}
    checks={}
    for attempt,run in enumerate((EXP/"runs"/PRIOR,v2),1):
        predictions=[p for p in read_rows(run/"predictions.jsonl") if p["case_id"]==CID and p["arm_id"]==ARM]
        if len(predictions)!=1 or predictions[0]["attempt"]!=attempt:
            raise ValueError("Prior single-case prediction absent or inconsistent")
        terminal=[e for e in read_rows(run/"requests.jsonl") if e["case_id"]==CID and
                  e["arm_id"]==ARM and e["event_type"]=="settled"]
        if len(terminal)!=1 or terminal[0]["attempt"]!=attempt or terminal[0]["step"]!=1:
            raise ValueError("Prior single-case provider charge absent or inconsistent")
        ids[run.name]=terminal[0]["request_id"]
        for p in (run/"requests.jsonl",run/"predictions.jsonl",run/"manifest.json",run/terminal[0]["response_path"]):
            checks[str(p.relative_to(ROOT))]=hash_file(p)
    return case,ids,checks

def preflight_budget(history,tokens):
    snap=transport.allowance(history)
    if snap["unknown_or_in_flight"] or any(e.get("contract_violations") for e in history):
        return "previous_unsettled_or_contract_violation"
    if snap["requests_left"]<1:
        return "request_count_limit"
    cap,output,_=transport.LIMITS[ARM]
    if tokens+64>cap:
        return "input_limit"
    if snap["tokens_used_or_held"]+cap+output>transport.old.HARD:
        return "hard_token_limit"
    if snap["tokens_used_or_held"]+cap+output>=transport.old.REVIEW:
        return "token_review_threshold"
    return None

def snapshot():
    with transport.old._locked(EXP/"runs"):
        return transport.old._history(EXP/"runs")

def prepare(parent):
    import e00_numeric_contract as method
    case,ids,frozen=prior_records(parent)
    document=visible(case)
    msgs,full_ids=method.fixed_messages(document)
    _,old_ids=v2_messages(document)
    if full_ids!=old_ids or len(full_ids)!=5 or evidence(document,full_ids) not in msgs[-1]["content"]:
        raise ValueError("Changed frozen top-five sources or excerpts")
    replays=[]
    for attempt,(run_id,rid) in enumerate(ids.items(),1):
        prior=registered_run(run_id)
        event=next(e for e in read_rows(prior/"requests.jsonl") if e["request_id"]==rid and e["event_type"]=="settled")
        raw=prior/event["response_path"]
        parsed=False
        reason=None
        try:
            method.decode(load(raw)["choices"][0]["message"]["content"],full_ids,document)
            parsed=True
        except (ValueError,KeyError,TypeError,IndexError,ArithmeticError) as exc:
            reason=str(exc)[:240]
        replays.append({"run_id":run_id,"attempt":attempt,"request_id":rid,"response_sha256":hash_file(raw),
                        "accepted_by_new_contract":parsed,"error":reason})
    tokens=count_prompt(msgs)
    history=snapshot()
    # Detect already-submitted revisions before creating another probe directory.
    if any(e.get("method_version")==VERSION and e["case_id"]==CID and e["arm_id"]==ARM for e in history):
        raise ValueError("A charged supplementary probe already exists")
    run,meta=start("E00-pilot",SCRIPTS)
    path=ROOT/case["visible_path"]
    frozen[str(path.relative_to(ROOT))]=case["visible_sha256"]
    ref=REFERENCE/"facts.jsonl"
    frozen[str(ref.relative_to(ROOT))]=hash_file(ref)
    schema=EXP/"schemas/e00-v2.schema.json"
    frozen[str(schema.relative_to(ROOT))]=hash_file(schema)
    meta.update(method_version=VERSION,case_order=[CID],arm_ids=[ARM],attempt=3,previous_run_id=parent.name,
        prior_run_ids=[PRIOR,parent.name],prior_request_ids=ids,model=MODEL,frozen_sha256=frozen,
        dataset_version=case["input_version"],reference_version="e00-v1",prompts="e00_numeric_contract.py",
        case_selected_after_v2=True,cohort_scope="one targeted malformed arithmetic prediction, prior v1 and v2 records retained",
        input_sha256=input_fingerprint(msgs),full_source_ids=full_ids,
        starting_ledger=transport.allowance(history),preflight_block=preflight_budget(history,tokens),
        budget={"new_requests":1,"soft_tokens":100000,"hard_tokens":190000,"max_tokens":384,
                "input_cap":6500,"headroom":64,"counted_tokens":tokens,"cumulative_requests":48,"cumulative_e00":32},
        commands=[f".venv/bin/python -B local-experiments/src/e00_numeric_probe.py prepare --parent {parent.name}",
                  f".venv/bin/python -B local-experiments/src/e00_numeric_probe.py execute --run {run.name}"])
    mkey={"protocol_version":PROTO,"exp_id":"E00-pilot","run_id":run.name,"case_id":CID,"arm_id":ARM,"attempt":3}
    probe_lineage(mkey,meta,history)
    json_out(run/"before_extraction.json",meta)
    jsonl(run/"cases.jsonl",[case|{"applicable_arms":[ARM],"probe_version":VERSION}])
    jsonl(run/"requests.jsonl",[])
    w=EXP/"work"/run.name/CID/ARM
    w.mkdir(parents=True)
    json_out(w/"input.json",{"messages":msgs,"full_source_ids":full_ids,"counted_tokens":tokens})
    json_out(run/"offline_validation.json",{"source_ids_and_complete_excerpts_verified":True,
             "prompt_tokens":tokens,"prior_response_replays":replays,"live_requests":0})
    print(run.name,flush=True)

def complete(run,meta,pred,detail):
    # Read the independent label only after the final prediction has been saved.
    ref=next(x for x in read_rows(REFERENCE/"facts.jsonl") if x["case_id"]==CID)
    result=pred["result"]
    measured=result is not None
    numerical=measured and result["label"] in {"entailed","refuted"} and bool(result["operands"]) and bool(result["calculation"])
    hit=(result["label"]==ref["label"]) if measured else None
    usage=read_rows(run/"requests.jsonl")
    last={e["request_id"]:e for e in usage}
    known=[e["usage"] for e in last.values() if e["event_type"]=="settled"]
    held=sum(e["reservation"]["total_tokens"] for e in last.values() if e["event_type"]!="settled")
    totals={k:sum(x[k] for x in known) for k in ("prompt_tokens","completion_tokens","total_tokens")}
    key={k:pred[k] for k in transport.old.KEY_FIELDS}
    assessed=measured or pred["status"]=="invalid_output"
    figures={"valid_structure":int(measured) if assessed else None,"numeric_contract_pass":int(numerical) if assessed else None,
             "label_match":int(hit) if measured else None,"requests":len(last),**totals,"unknown_reserved":held}
    rows=[]; summary=[]
    for metric,value in figures.items():
        unit="tokens" if metric.endswith("tokens") or metric=="unknown_reserved" else "requests" if metric=="requests" else "ratio"
        rows.append({**key,"metric_id":metric,"target_id":CID,"reference_version":"e00-v1",
                     "prediction_ref":"predictions.jsonl#L1","score":value,"numerator":value,
                     "denominator":1 if value is not None else None,"unit":unit,
                     "status":"scored" if value is not None else "not_applicable",
                     "reason":detail,"manual_review_ref":None})
        summary.append({"protocol_version":PROTO,"run_id":run.name,"exp_id":"E00-pilot","arm_id":ARM,
            "stratum":"posthoc_numeric_probe","metric_id":metric,"n_planned":1,"n_attempted":int(bool(last)),
            "n_completed":int(pred["status"]=="completed"),"n_pending":int(pred["status"] in {"not_run","budget_blocked"}),
            "n_failed":int(pred["status"] in {"invalid_output","failed"}),
            "numerator":value if value is not None else "null","denominator":1 if value is not None else "null",
            "value":value if value is not None else "null","unit":unit})
    if (run/"scores.jsonl").exists():
        if read_rows(run/"scores.jsonl")!=rows:
            raise ValueError("Previously written supplemental scores differ")
    else:
        jsonl(run/"scores.jsonl",rows)
    if (run/"summary.csv").exists():
        with (run/"summary.csv").open(newline="",encoding="utf-8") as stream:
            if list(csv.DictReader(stream))!=[{k:str(v) for k,v in s.items()} for s in summary]:
                raise ValueError("Previously written supplemental summary differs")
    else:
        summary_out(run/"summary.csv",summary)
    report=["# E00 数值输出合约补充诊断","",f"运行 `{run.name}`。题号 `{CID}`，固定检索 `{ARM}`，第 3 次尝试。",
        "案例依据前次观察选定。此报告仅评价单题修复可行性，原八题成绩保留。",
        "",f"执行状态 `{pred['status']}`。记录原因 `{detail}`。", "",
        "| 有效结构 | 数值约束通过 | 参考标签一致 | 请求 | 已结算 token | 未知用量预留 |",
        "|---:|---:|---:|---:|---:|---:|",
        f"| {int(measured) if assessed else '未测'} | {int(numerical) if assessed else '未测'} | {int(hit) if measured else '未测'} | {len(last)} | {totals['total_tokens']} | {held} |","",
        "数值合约检验引文中是否出现操作数及计算是否可复现。引文是否足以解释整条主张仍需独立评阅。",
        "两次历史响应的离线重放见 offline_validation.json，跨版本预算见 manifest.json。"]
    (run/"report.md").write_text("\n".join(report)+"\n")
    meta.update(status=pred["status"],outcome=figures,final_ledger=transport.allowance(snapshot()))
    finish(run,meta)

def execute(run):
    import e00_numeric_contract as method
    with driver_lock(run):
        if (run/"manifest.json").exists():
            print(load(run/"manifest.json")["outcome"])
            return
        reg=verify_frozen(run)
        if reg["method_version"]!=VERSION or reg["case_order"]!=[CID] or reg["attempt"]!=3:
            raise ValueError("Not a registered numeric probe")
        case=read_rows(run/"cases.jsonl")[0]; v=visible(case)
        msgs,ids=method.fixed_messages(v); tokens=count_prompt(msgs)
        if ids!=reg["full_source_ids"] or input_fingerprint(msgs)!=reg["input_sha256"]:
            raise ValueError("Frozen stimulus changed")
        key={"protocol_version":PROTO,"run_id":run.name,"exp_id":"E00-pilot","case_id":CID,"arm_id":ARM,"attempt":3}
        if (run/"predictions.jsonl").exists():
            pred=read_rows(run/"predictions.jsonl")[0]
            complete(run,reg,pred,pred["error_code"] or "settled_and_decoded")
            return
        history=snapshot()
        own=probe_lineage(key,reg,history)
        stop=None if own else reg["preflight_block"] or preflight_budget(history,tokens)
        pred={**key,"method_version":VERSION,"previous_run_id":reg["previous_run_id"],"prior_run_ids":reg["prior_run_ids"],
              "status":"not_run","input_sha256":None,"result":None,"error_code":stop,"evidence":[],
              "raw_output_path":None,"elapsed_ms":None}
        if not stop:
            t=time.monotonic()
            pred["input_sha256"]=reg["input_sha256"]
            try:
                k=credential()
                if not own:
                    check_model(k)
                res=numeric_transport(reg).invoke(run,key,msgs,k,reg,step=1,deadline=t+300)
                p=run/"online_raw"/CID/ARM/"step-1/response.json"
                pred["raw_output_path"]=str(p.relative_to(run))
                try:
                    val=method.decode(res["choices"][0]["message"]["content"],ids,v)
                    pred.update(status="completed",result=val,evidence=val["evidence_ids"])
                except (ValueError,KeyError,TypeError,IndexError,ArithmeticError) as exc:
                    pred.update(status="invalid_output",error_code="numeric_contract",parse_detail=str(exc)[:240])
            except BudgetStop as exc:
                pred.update(status="budget_blocked",error_code=exc.code)
            except ServiceStop as exc:
                pred.update(status="failed" if exc.sent else "not_run",error_code=exc.code)
                p=run/"online_raw"/CID/ARM/"step-1/response.json"
                if p.exists():
                    pred["raw_output_path"]=str(p.relative_to(run))
            pred["elapsed_ms"]=round(1000*(time.monotonic()-t))
        else:
            pred["status"]="budget_blocked"
        jsonl(run/"predictions.jsonl",[pred])
        complete(run,reg,pred,pred["error_code"] or "settled_and_decoded")
        print(pred["status"],pred["error_code"],flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase",choices=("prepare","execute"))
    p.add_argument("--run");p.add_argument("--parent")
    args=p.parse_args()
    if args.phase=="prepare":
        prepare(registered_run(args.parent))
    else:
        execute(registered_run(args.run))
