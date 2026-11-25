"""Summarize and independently replay the registered N01 offline and hosted artifacts."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from n01_methods import RULE_OPERANDS, messages, normalize_response, rule_arm, score_case
from protocol_guards import input_fingerprint
from run_common import CSV_COLS, EXP, ROOT, hash_file, jsonl, summary_out
from validate_preflight import read_json, read_jsonl

GOLD=EXP/"manifests/reference/n01-v1/facts.jsonl"
FROZEN=EXP/"manifests/n01-v1"
ARMS=("N-E","N-L","N-H")
PENDING={"not_run","budget_blocked"}
FAILED={"invalid_output","failed","timeout"}
METRIC_GROUP={"target_hit":"error","case_alarm":"error","target_hit_lower":"error","target_hit_upper":"error",
              "clean_false_alarm":"clean","clean_false_alarm_lower":"clean","clean_false_alarm_upper":"clean",
              "clean_unresolved":"clean","review":"all","execution_failure":"all","unexecuted":"all"}

def require(test, message):
    if not test:
        raise ValueError(message)

def raw_path(run, relative):
    require(isinstance(relative,str) and not Path(relative).is_absolute(),"Expected a run-relative file")
    path=(run/relative).resolve()
    require(path.is_relative_to(run) and path.is_file(),"Unavailable raw artifact: "+relative)
    return path

def pairs(run):
    cases=read_jsonl(run/"cases.jsonl")
    gold={r["case_id"]:r for r in read_jsonl(GOLD)}
    roster={r["case_id"]:r for r in read_jsonl(FROZEN/"cases.jsonl")}
    require(len(cases)==len(gold)==len(roster)==8 and
            {c["case_id"] for c in cases}==gold.keys()==roster.keys(),"Expected the eight frozen issuers/cases")
    visible={}
    for case in cases:
        cid=case["case_id"]
        frozen=roster[cid]
        require(case["issuer_id"]==frozen["issuer_id"]==gold[cid]["issuer_id"],"Wrong issuer")
        path=ROOT/frozen["visible_path"]
        require(hash_file(path)==frozen["visible_sha256"],"Visible table changed: "+cid)
        visible[cid]=read_json(path)
    predictions = read_jsonl(run/"predictions.jsonl")
    keys=[(p["case_id"],p["arm_id"]) for p in predictions]
    require(len(keys)==24 and set(keys)=={(c,a) for c in gold for a in ARMS},"Incorrect paired design")
    for p in predictions:
        require(p["run_id"]==run.name and p["attempt"]==1 and p["exp_id"]=="N01-pilot" and
                p["protocol_version"]=="finreader-pilot/1.0","Wrong run key")
        require(p["status"] in {"completed","partial",*FAILED,*PENDING},"Unknown execution status")
    return cases,gold,visible,predictions

def accounting(run, predictions, visible, offline):
    groups=defaultdict(list)
    preds={(p["case_id"],p["arm_id"]):p for p in predictions}
    for e in read_jsonl(run/"requests.jsonl"):
        require(e["arm_id"] in {"N-L","N-H"} and (e["case_id"],e["arm_id"]) in preds and
                e["run_id"]==run.name and e["exp_id"]=="N01-pilot" and e["attempt"]==1 and e["step"]==1,
                "Unexpected hosted event")
        groups[e["request_id"]].append(e)
    by_pair={}
    usage={a:Counter() for a in ARMS}
    for req_id,events in groups.items():
        require(len(events) in (1,2) and events[0]["event_type"]=="reserved","Unexpected ledger lifecycle")
        first,last=events[0],events[-1]
        require(all(last[k]==first[k] for k in ("request_id","case_id","arm_id","reservation","input_sha256","request_path","step")),
                "Reservation identity changed")
        cid,arm=first["case_id"],first["arm_id"]
        require((cid,arm) not in by_pair,"Duplicate one-call N01 condition")
        body=read_json(raw_path(run,first["request_path"]))
        require(input_fingerprint(body)==first["input_sha256"],"Request digest changed")
        expected_messages=messages(visible[cid],arm,offline[cid] if arm=="N-H" else None)
        require(body["messages"]==expected_messages,"Model received a different stimulus or a reference")
        require(body["model"]=="Qwen/Qwen3.8-27B" and body["max_tokens"]==480 and
                body.get("enable_thinking") is False and body["temperature"]==0.2 and body["top_p"]==0.95 and
                not body.get("stream",False),"Wrong N01 model condition")
        cap=3500 if arm=="N-L" else 4000
        require(first["counted_prompt_tokens"]<=cap and first["reservation"]["total_tokens"]==cap+480,
                "Unexpected reservation or input over limit")
        totals=usage[arm]
        totals["requests"]+=1
        if last["event_type"]=="settled":
            require(len(events)==2,"Missing reservation")
            response=read_json(raw_path(run,last["response_path"]))
            u=last["usage"]
            require(isinstance(u,dict) and u==response.get("usage"),"Usage differs from provider response")
            require(all(type(u[k]) is int and u[k]>=0 for k in ("prompt_tokens","completion_tokens","total_tokens"))
                    and u["prompt_tokens"]+u["completion_tokens"]==u["total_tokens"],"Invalid settled usage")
            for name in ("prompt_tokens","completion_tokens","total_tokens"):
                totals[name]+=u[name]
            totals["settled"]+=1
            totals["reasoning_tokens"]+=(u.get("completion_tokens_details") or {}).get("reasoning_tokens",0) or 0
        else:
            require(last["event_type"] in {"reserved","usage_unknown"} and last.get("usage") is None,"Unexpected missing usage")
            totals["unknown"]+=1
            totals["unsettled_reservation"]+=first["reservation"]["total_tokens"]
        by_pair[cid,arm]=last
    return usage,by_pair

def verify_outputs(run,visible,predictions):
    offline={cid:rule_arm(doc) for cid,doc in visible.items()}
    usage,events=accounting(run,predictions,visible,offline)
    for p in predictions:
        cid,arm,status=p["case_id"],p["arm_id"],p["status"]
        if arm=="N-E":
            if status=="completed":
                native=read_json(raw_path(run,p["raw_output_path"]))
                require(native==offline[cid] and p["result"]==native["result"],"Native rules or evidence mismatch")
            continue
        event=events.get((cid,arm))
        if status=="completed":
            require(event and event["event_type"]=="settled" and not event.get("contract_violations") and
                    event["http_status"]==200,"Completed prediction lacks a conformant response")
            raw=raw_path(run,p["raw_output_path"])
            require(raw==raw_path(run,event["response_path"]),"Wrong response referenced")
            content=read_json(raw)["choices"][0]["message"]["content"]
            require(normalize_response(content,visible[cid])==p["result"],"Normalized output differs from raw response")
        if status in PENDING:
            require(not event and p["result"] is None and p["raw_output_path"] is None,"Unsent condition has a response")
    return offline,usage

def metrics(run,predictions,gold):
    ref_version=hash_file(GOLD)
    rows=[]
    for line,p in enumerate(predictions,1):
        rows.extend(score_case(p,gold[p["case_id"]],ref_version,f"predictions.jsonl#L{line}"))
    summary=[]
    for arm in ARMS:
        for metric,stratum in METRIC_GROUP.items():
            group=[r for r in rows if r["arm_id"]==arm and r["metric_id"]==metric]
            groups=Counter()
            for r in group:
                status=r["execution_status"]
                groups["attempted"]+=int(status not in PENDING)
                if status in FAILED:
                    groups["failed"]+=1
                elif status in PENDING or r["status"]!="scored" or status=="partial":
                    groups["pending"]+=1
                else:
                    groups["completed"]+=1
            n=sum(r["numerator"] for r in group if r["numerator"] is not None)
            d=sum(r["denominator"] for r in group if r["denominator"] is not None)
            summary.append({"protocol_version":"finreader-pilot/1.0","run_id":run.name,"exp_id":"N01-pilot","arm_id":arm,
                            "stratum":stratum,"metric_id":metric,"n_planned":len(group),"n_attempted":groups["attempted"],
                            "n_completed":groups["completed"],"n_pending":groups["pending"],"n_failed":groups["failed"],
                            "numerator":n,"denominator":d,"value":n/d if d else "null","unit":"case"})
    return rows,summary

def make_report(run,cases,gold,vis,predictions,rows,summary,offline,usage):
    by_pair={(p["case_id"],p["arm_id"]):p for p in predictions}
    counts={(s["arm_id"],s["metric_id"]):s for s in summary}
    freeze=read_json(FROZEN/"freeze.json")
    outcome={(s["case_id"],s["arm_id"],s["metric_id"]):s["score"] for s in rows}
    labels={"difference":"报错","no_difference":"无差异","review":"待复核"}
    def ratio(arm,metric):
        r=counts[arm,metric]
        return f"{r['numerator']}/{r['denominator']}" if r["denominator"] else "未测"
    def interval(arm,prefix):
        lo,hi=[counts[arm,prefix+s] for s in ("_lower","_upper")]
        return f"{lo['numerator']}/{lo['denominator']} 至 {hi['numerator']}/{hi['denominator']}"
    text=["# N01-pilot 数值审计与目标定位", "",f"运行编号 `{run.name}`。规约版本 `finreader-pilot/1.0`。", "",
        "## 预注册范围与方法", "",
        f"FinVerBench 作者取整诊断索引固定于 `{freeze['dataset_revision']}`。核查 108 项后，排除 3 项注错字段不可见的案例。"
        "在四类可见错误中各取 1 项，另取 4 个无错对照。按原 ID 稳定排序、种子 42 分层抽样。冻结后保留所有按计划抽中的案例。",
        "",f"首批校准案例为 {'、'.join(freeze['calibration_case_ids'])}。八个案例均用同一份公开展示表格、期间、币种和规则描述。"
        "N-E 调用项目的六项确定性勾稽规则。展示表同时作为事实和规则证据。原生规则只取本期，缺少操作数时返回待复核。"
        "N-L 用单轮模型直接核查，N-H 在同一输入后附加 N-E 的逐规则结果。两组模型均为 SiliconFlow 的 Qwen/Qwen3.8-27B，"
        "非流式，关闭思考，temperature=0.2，top_p=0.95，单次输出上限 480 token。", "",
        "## 逐方法结果", "",
        "| 方法 | 定位命中／已测错误 | 定位命中界限（计划 4 例） | 整例告警／已测错误 | 已知误报／有明确判断的无错对照 | 误报率界限（计划 4 例） | 待复核判断 | 执行失败 | 未执行 |",
        "|---|---:|---|---:|---:|---|---:|---:|---:|"]
    for arm in ARMS:
        text.append(f"| {arm} | {ratio(arm,'target_hit')} | {interval(arm,'target_hit')} | {ratio(arm,'case_alarm')} | "
                    f"{ratio(arm,'clean_false_alarm')} | {interval(arm,'clean_false_alarm')} | "
                    f"{counts[arm,'review']['numerator']} | {counts[arm,'execution_failure']['numerator']} | "
                    f"{counts[arm,'unexecuted']['numerator']} |")
    text+=["","实测分母仅计有可判结果的案例。错误案例的明确待复核表示未发出定位告警。无错对照的待复核、失败和未执行均在误报率界限中计为未决。"
           "定位要求具体目标及其展示证据，或提交受影响的规则和完整操作数证据。", "",
           "## 逐案例配对", "",
           "| 公司与财年 | 样本标签 | 目标所在的本期规则（可执行） | 原生可执行规则 | N-E | N-L | N-H |",
           "|---|---|---|---|---|---|---|"]
    for case in cases:
        cid=case["case_id"]
        ref=gold[cid]
        coverage=offline[cid]["rule_coverage"]
        target_rules=[r for r,members in RULE_OPERANDS.items() if ref["target_id"] in members and coverage[r]]
        outputs=[]
        for arm in ARMS:
            p=by_pair[cid,arm]
            phrase=labels[p["result"]["verdict"]] if p["status"]=="completed" else p["status"]
            if ref["has_error"] and p["status"]=="completed":
                phrase += "，命中" if outcome[cid,arm,"target_hit"] else "，未命中"
            outputs.append(phrase)
        description=("无错对照" if not ref["has_error"] else str(ref["error_category"])+" / "+str(ref["error_type"]))
        text.append(f"| {vis[cid]['company']} {case['period']} | {description} | "
                    f"{'、'.join(target_rules) if target_rules else ('无' if ref['has_error'] else '不适用')} | "
                    f"{'、'.join(r for r,v in coverage.items() if v) or '无'} | {' | '.join(outputs)} |")
    text+=["","## 计算资源、失败与局限","",
           "| 方法 | 出站请求 | 已结算请求 | 已结算输入 token | 已结算输出 token | 已结算合计 | 用量未知请求 | 仍预留 token |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for arm in ARMS:
        u=usage[arm]
        text.append(f"| {arm} | {u['requests']} | {u['settled']} | {u['prompt_tokens']} | {u['completion_tokens']} | "
                    f"{u['total_tokens']} | {u['unknown']} | {u['unsettled_reservation']} |")
    reasons=Counter((p["arm_id"],p["status"],p.get("error_code")) for p in predictions if p["status"]!="completed")
    text.extend(["","未完成或失败按状态及错误码分组。"]+
                ([f"- {a} · {s} · `{e}` · {n} 例" for (a,s,e),n in reasons.items()] if reasons else ["全部 24 次条件运行均已返回有效结构。"]))
    text+=["","已结算 token 仅使用供应商响应。未知用量保留预留，未发请求的条件单列。评测采用规则和结构化证据 ID 自动计分，人工裁决数为 0。"
           "N-E 的六条本期规则对跨年度、数量级及部分跨表关系的覆盖有限。四个无错对照和四个可见错误仅用于配对诊断。"
           "论文表 11 采用 105 项可见样本上的整例二分类，指标和样本与本表分别报告。"
           " [作者取整实验](https://arxiv.org/html/2605.29586#S6.SS5)",
           "","## 复核","",
           "运行清单记录代码提交、机器环境和冻结指纹，逐案预测及当次请求的脱敏副本保存在本地运行目录。"
           "在仓库根目录执行以下只读命令可从观察记录重算。","","```sh",
           f".venv/bin/python -B local-experiments/src/report_n01.py --run-dir {run.relative_to(ROOT)} --validate","```",""]
    return "\n".join(text)

def compute(run):
    before=read_json(run/"before_extraction.json")
    require(before["run_id"]==run.name,"Wrong preregistered run")
    cases,gold,vis,preds=pairs(run)
    offline,usage=verify_outputs(run,vis,preds)
    rows,summary=metrics(run,preds,gold)
    return rows,summary,make_report(run,cases,gold,vis,preds,rows,summary,offline,usage),usage

def summarize(run):
    run=Path(run).resolve()
    rows,summary,report,_=compute(run)
    names=("scores.jsonl","summary.csv","report.md")
    require(all(not (run/n).exists() for n in names),"Derived outputs already exist")
    jsonl(run/names[0],rows)
    summary_out(run/names[1],summary)
    with (run/names[2]).open("x",encoding="utf-8") as f: f.write(report)

def validate(run):
    run=Path(run).resolve()
    rows,summary,report,usage=compute(run)
    require(read_jsonl(run/"scores.jsonl")==rows,"Scores cannot be reproduced")
    with (run/"summary.csv").open(newline="",encoding="utf-8") as f:
        reader=csv.DictReader(f)
        require(reader.fieldnames==CSV_COLS,"Invalid summary header")
        require(list(reader)==[{k:str(v) for k,v in row.items()} for row in summary],"Incorrect metric denominator or count")
    require((run/"report.md").read_text()==report,"Report differs from rebuilt report")
    require(len(rows)==168 and all(s["n_completed"]+s["n_pending"]+s["n_failed"]==s["n_planned"] for s in summary),
            "Incomplete group coverage")
    return {"run_id":run.name,"predictions":24,"scores":len(rows),"summary_rows":len(summary),
            "requests":sum(u["requests"] for u in usage.values()),"settled_tokens":sum(u["total_tokens"] for u in usage.values()),
            "unknown_requests":sum(u["unknown"] for u in usage.values()),"unsettled_reserved_tokens":sum(u["unsettled_reservation"] for u in usage.values())}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir",type=Path,required=True)
    parser.add_argument("--validate",action="store_true")
    args=parser.parse_args()
    if not args.validate:
        summarize(args.run_dir)
    print(json.dumps(validate(args.run_dir),ensure_ascii=False))
