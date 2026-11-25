"""Preregister and execute the two FinDVer calibration cases shared with the N01 gate."""
import json
import time
from collections import defaultdict
from pathlib import Path

from e00_calibration import (REFERENCE, VISIBLE, answer_messages, decode_answer, decode_selection,
                             fixed_messages, selector_messages)
from n01_online import BudgetStop, ServiceStop, count_prompt, invoke
from protocol_guards import input_fingerprint
from run_common import EXP, ROOT, finish, hash_file, json_out, jsonl, read_rows, start, summary_out
from run_n01 import BASE_SCRIPTS, MODEL_CONFIG, append_prediction, blocks, common_key, load, verify_frozen

ARMS = ("E-F1", "E-A1")


def stage_e():
    cfg = load(VISIBLE/"freeze.json")
    for name, sha in cfg["files_sha256"].items():
        if hash_file(ROOT/name) != sha:
            raise ValueError("Frozen FinDVer data differ: "+name)
    if hash_file(EXP/"src/e00_calibration.py") != cfg["freeze_program_sha256"]:
        raise ValueError("Frozen retrieval logic differs from registration")
    roster = read_rows(VISIBLE/"cases.jsonl")
    selected = cfg["calibration_case_ids"]
    cohort = {r["case_id"]: r for r in roster}
    if len(roster)!=8 or len(selected)!=2 or {cohort[i]["stratum"] for i in selected}!={"numeric","ie"}:
        raise ValueError("Expected the registered 2-of-8 pilot calibration batch")
    run, meta = start("E00-pilot", BASE_SCRIPTS+["run_e_calibration.py","e00_calibration.py",
        "fetch_findver_calibration.py","fetch_calibration_reports.py","freeze_n01.py"])
    files = dict(cfg["files_sha256"])
    for p in (VISIBLE/"freeze.json",EXP/"configs/siliconflow-pilot-v1.json"):
        files[str(p.relative_to(ROOT))] = hash_file(p)
    meta.update(model=MODEL_CONFIG["model"],budget=MODEL_CONFIG,dataset_version=cfg["dataset_revision"],
                reference_version=cfg["registration"],frozen_sha256=files,calibration_case_ids=selected,
                run_scope="two registered E00 calibration cases only",
                deferred_case_ids=[r["case_id"] for r in roster if r["case_id"] not in selected],
                online_order={i:list(ARMS if n%2==0 else ARMS[::-1]) for n,i in enumerate(selected)},
                prompts="frozen in e00_calibration.py",source_corpus="author filing-level JSON paragraphs and tables",
                commands=[".venv/bin/python -B local-experiments/src/run_n01.py prepare-e",
                   f".venv/bin/python -B local-experiments/src/run_n01.py calibration --n-run <N01-run> --e-run {run.name}"])
    json_out(run/"before_extraction.json",meta)
    jsonl(run/"cases.jsonl",roster)
    jsonl(run/"predictions.jsonl",[])
    jsonl(run/"requests.jsonl",[])
    for ident in selected:
        visible = load(ROOT/cohort[ident]["visible_path"])
        for arm in ARMS:
            work = EXP/"work"/run.name/ident/arm
            work.mkdir(parents=True)
            msgs, ids = (fixed_messages if arm=="E-F1" else selector_messages)(visible)
            json_out(work/"step-1-input.json",{"messages":msgs,"source_ids":ids,"prompt_tokens":count_prompt(msgs),
                                              "input_sha256":input_fingerprint(msgs)})
    print(run.name,flush=True)
    return run


def _measure(run,c,arm,api_key):
    key = common_key(run,c,arm)
    pred = blocks(run,c,arm,None)
    visible = load(ROOT/c["visible_path"])
    first = load(EXP/"work"/run.name/c["case_id"]/arm/"step-1-input.json")
    msgs, catalog = (fixed_messages if arm=="E-F1" else selector_messages)(visible)
    if msgs!=first["messages"] or input_fingerprint(msgs)!=first["input_sha256"] or catalog!=first["source_ids"]:
        raise ValueError("Registered source blocks or messages changed")
    pred["input_sha256"] = first["input_sha256"]
    shown = list(catalog) if arm=="E-F1" else []
    stop = None
    started = time.monotonic()
    trace=[]
    try:
        for step in range(1, 2 if arm=="E-F1" else 4):
            log={"step":step,"input_sha256":input_fingerprint(msgs),"counted_prompt_tokens":count_prompt(msgs),
                 "full_source_ids":list(shown),"catalogue_ids":list(catalog),"status":"planned"}
            trace.append(log)
            # The registration restricts openings to full units; an oversized selection is recorded intact.
            work = EXP/"work"/run.name/c["case_id"]/arm
            if step>1:
                json_out(work/f"step-{step}-input.json",{"messages":msgs,**log})
            response = invoke(run,key,msgs,api_key,step=step,deadline=started+300)
            reply = response["choices"][0]["message"]["content"]
            log.update(status="received",response_id=response.get("id"))
            if arm=="E-A1" and step==1:
                opened = decode_selection(reply,catalog)
            else:
                remaining = [i for i in catalog if i not in shown] if arm=="E-A1" and step==2 else []
                answer = decode_answer(reply,shown,remaining)
                if "request_ids" not in answer:
                    pred.update(status="completed",result=answer,evidence=answer["evidence_ids"],error_code=None)
                    break
                opened = answer["request_ids"]
            shown.extend(opened)
            log["opened_ids"]=opened
            msgs = answer_messages(visible,msgs,reply,opened,final=step==2)
        if pred["status"]=="not_run":
            raise ValueError("No final response within the registered step count")
    except BudgetStop as exc:
        pred.update(status="budget_blocked",error_code=exc.code)
        if exc.code!="input_limit":
            stop=exc.code
    except ServiceStop as exc:
        pred.update(status="timeout" if "timeout" in exc.code.lower() else ("failed" if exc.sent else "not_run"),
                    error_code=exc.code)
        stop=exc.code
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        pred.update(status="invalid_output",error_code="response_schema",parse_detail=str(exc)[:200])
    # Raw provider content is already persisted by transport. The trace also exposes
    # local pre-dispatch blocks, including oversized full-table openings.
    dest=run/"raw"/c["case_id"]/arm/"trace.json"
    dest.parent.mkdir(parents=True,exist_ok=True)
    json_out(dest,{"case_id":c["case_id"],"arm_id":arm,"steps":trace,"status":pred["status"],
                  "error_code":pred["error_code"],"source_sha256":c["source_sha256"]})
    pred["raw_output_path"] = str(dest.relative_to(run))
    pred["elapsed_ms"] = round(1000*(time.monotonic()-started))
    append_prediction(run,pred)
    print(c["case_id"],arm,pred["status"],pred["error_code"],flush=True)
    return stop


def execute_e(run,api_key):
    meta = verify_frozen(run)
    cohort = {c["case_id"]:c for c in read_rows(run/"cases.jsonl")}
    present = {(p["case_id"],p["arm_id"]) for p in read_rows(run/"predictions.jsonl")}
    for cid in meta["calibration_case_ids"]:
        for arm in meta["online_order"][cid]:
            if (cid,arm) not in present:
                reason = _measure(run,cohort[cid],arm,api_key)
                if reason:
                    return reason
    return None


def finish_e(run,stop):
    meta = verify_frozen(run)
    ids = meta["calibration_case_ids"]
    cohort = {c["case_id"]:c for c in read_rows(run/"cases.jsonl")}
    reference = {r["case_id"]:r for r in read_rows(REFERENCE/"facts.jsonl")}
    preds = {(p["case_id"],p["arm_id"]):p for p in read_rows(run/"predictions.jsonl")}
    for cid in ids:
        for arm in ARMS:
            if (cid,arm) not in preds:
                pred=blocks(run,cohort[cid],arm,stop or "calibration_held")
                append_prediction(run,pred)
                preds[cid,arm]=pred
    if len(preds)!=4:
        raise ValueError("Calibration scope requires exactly four condition records")
    event_by_id={}
    for e in read_rows(run/"requests.jsonl"):
        event_by_id[e["request_id"]]=e
    scores=[]
    summary=[]
    resources=[]
    for arm in ARMS:
        stats=defaultdict(list)
        for cid in ids:
            pred=preds[cid,arm]
            key=common_key(run,cohort[cid],arm)
            events=[e for e in event_by_id.values() if e["arm_id"]==arm and e["case_id"]==cid]
            known=[e["usage"] for e in events if e["event_type"]=="settled"]
            hold=sum(e["reservation"]["total_tokens"] for e in events if e["event_type"]!="settled")
            observed=pred["result"] or {}
            delivered=pred["status"]=="completed"
            hit=int(delivered and observed.get("label")==reference[cid]["label"])
            awaiting=bool(hit and observed.get("evidence_ids"))
            # Empirical joint success requires independent human judgement. A wrong
            # class or absence of cited evidence precludes success without a reviewer.
            measures={"label_correct":(hit, "scored"),"joint_success":(None if awaiting else 0,"awaiting_human" if awaiting else "scored"),
                      "joint_lower_bound":(0,"scored"),"joint_upper_bound":(int(awaiting),"scored"),
                      "request_count":(len(events),"scored"),"known_prompt_tokens":(sum(u["prompt_tokens"] for u in known),"scored"),
                      "known_completion_tokens":(sum(u["completion_tokens"] for u in known),"scored"),
                      "known_total_tokens":(sum(u["total_tokens"] for u in known),"scored"),
                      "unknown_reserved_tokens":(hold,"scored")}
            for metric,(value,status) in measures.items():
                unit="tokens" if metric.endswith("tokens") else "requests" if metric=="request_count" else "ratio"
                scores.append({**key,"metric_id":metric,"target_id":cid,"reference_version":"e00-v1",
                    "prediction_ref":f"predictions.jsonl#{cid}/{arm}","score":value,"numerator":value,"denominator":1,
                    "unit":unit,"status":status,"manual_review_ref":None,"reason":("independent_evidence_review_pending" if awaiting and metric=="joint_success"
                    else pred["error_code"] or "registered_first_attempt")})
                stats[metric].append((value,status,unit,pred["status"],bool(events)))
            resources.append((cid,arm,pred["status"],hit,awaiting,len(events),sum(u["total_tokens"] for u in known),hold))
        for metric,values in stats.items():
            nums=[v[0] for v in values if v[0] is not None]
            pending=sum(st=="awaiting_human" or execution=="not_run" for _,st,_,execution,_ in values)
            failed=sum(execution not in {"completed","not_run"} for _,_,_,execution,_ in values)
            is_resource=metric=="request_count" or metric.endswith("tokens")
            if is_resource:
                pending=failed=0
            num=sum(nums) if len(nums)==len(values) else "null"
            summary.append({"protocol_version":meta["protocol_version"],"run_id":run.name,"exp_id":"E00-pilot",
                "arm_id":arm,"stratum":"calibration","metric_id":metric,"n_planned":2,
                "n_attempted":sum(has_events for *_,has_events in values),"n_completed":2-pending-failed,
                "n_pending":pending,"n_failed":failed,"numerator":num,"denominator":2,
                "value":num/2 if num!="null" else "null","unit":values[0][2]})
    jsonl(run/"scores.jsonl",scores)
    summary_out(run/"summary.csv",summary)
    lines=["# E00-pilot 首批证据核验","",f"运行编号 `{run.name}`。FinDVer testmini 已冻结 8 题；本批执行其中 2 题，信息抽取和数值推理各 1 题。其余 6 题保留在 cases.jsonl，未纳入本批成绩。",
        "",f"数据版本 `{meta['dataset_version']}`。E-F1 将 BM25 前五个完整原文单元交给模型。E-A1 从同一申报前十二项预览中选取原文，最多三次模型调用。所有完整输入连同历史使用固定分词器计数。模型为 `{meta['model']}`。",
        "","| 题号 | 条件 | 状态 | 标签命中 | 待人工核验证据 | 请求 | 已知 token | 未知用量预留 |","|---|---|---|---:|---:|---:|---:|---:|"]
    for cid,arm,status,hit,awaiting,n,total,hold in resources:
        lines.append(f"| {cid} | {arm} | {status} | {hit} | {int(awaiting)} | {n} | {total} | {hold} |")
    for arm in ARMS:
        vals=[x for x in resources if x[1]==arm]
        lines.extend(["",f"{arm} 标签命中 {sum(x[3] for x in vals)}/2。当前可确认的联合成功率下界为 0/2，上界为 {sum(x[4] for x in vals)}/2。"])
    lines.extend(["","按首次尝试端到端计数；超限、失败与未交付有效标签均未命中。联合成功要求标签正确和引文充分。标签正确且提交引文的案例进入独立人工评阅，结果待定。后续新运行应与本次首次记录分别报告。",
        "",f"服务异常或剩余条件停因：{stop or '无'}。逐步候选、原件指纹、提示 SHA、返回 ID 和用量见 raw/、online_raw/ 和 requests.jsonl。复现命令、版本和模板哈希见 manifest.json。"])
    (run/"report.md").write_text("\n".join(lines)+"\n")
    meta.update(stop_reason=stop,resource_ledger="requests.jsonl",calibration_completed=len(preds),
                formal_full_cohort_completed=False)
    finish(run,meta)
