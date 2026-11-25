"""Version-aware E00 reservations; the frozen v1 tokenizer, service and settlement format are reused."""
import hashlib
import json
import re
import time
import uuid
from pathlib import Path

import requests
import n01_online as old
from protocol_guards import canonical_json, publish_json_once
from run_common import EXP, PROTO, now

BudgetStop, ServiceStop = old.BudgetStop, old.ServiceStop
CONFIG_VERSION = "e00-v2"
LIMITS = {"E-F1": (6500,384,1), "E-A1": (3500,384,3)}

def allowance(history):
    total_n = len(history)
    e_n = sum(e["exp_id"] == "E00-pilot" for e in history)
    used = sum(e["usage"]["total_tokens"] if e["event_type"] == "settled" else
               e["reservation"]["total_tokens"] for e in history)
    return {"requests_left":min(48 - total_n, 32 - e_n), "tokens_used_or_held":used,
            "unknown_or_in_flight":sum(e["event_type"]!="settled" for e in history)}

def budget_snapshot(runs):
    with old._locked(runs):
        return allowance(old._history(runs))

def make_body(messages, arm):
    return {"model":old.MODEL,"messages":messages,"stream":False,"enable_thinking":False,
            "temperature":0.2,"top_p":0.95,"max_tokens":LIMITS[arm][1],
            "response_format":{"type":"json_object"}}

def check_attempt(key, registered, history):
    arm, cid = key["arm_id"], key["case_id"]
    prior = registered["previous_run_id"] if cid in registered["calibration_case_ids"] else None
    expected = 2 if prior else 1
    if key["attempt"] != expected or cid not in registered["case_order"] or arm not in {"E-A1","E-F1"}:
        raise ValueError("Request identity differs from the preregistered revision")
    seen = [e for e in history if (e["exp_id"],e["case_id"],e["arm_id"])==("E00-pilot",cid,arm)]
    foreign = [e for e in seen if e["run_id"] != key["run_id"]]
    if any(e["run_id"] != prior or e["attempt"] != 1 for e in foreign):
        raise BudgetStop("already_attempted_in_other_run")
    if prior and not foreign:
        raise ValueError("Missing first-version ledger")
    own = [e for e in seen if e["run_id"]==key["run_id"]]
    if any(e["attempt"] != expected or e.get("method_version") != CONFIG_VERSION for e in own):
        raise ValueError("Unexpected same-run condition identity")
    return own

def reserve_or_replay(run, key, step, body, count, registered, deadline):
    cap, outcap, max_steps = LIMITS[key["arm_id"]]
    digest = hashlib.sha256(canonical_json(body).encode()).hexdigest()
    if not 1 <= step <= max_steps:
        raise BudgetStop("step_limit")
    with old._locked(run.parent):
        history=old._history(run.parent)
        own=check_attempt(key,registered,history)
        saved=next((e for e in own if e["step"]==step),None)
        if saved:
            if saved["input_sha256"] != digest:
                raise ValueError("Inputs changed after dispatch")
            if saved["event_type"]!="settled" or saved.get("contract_violations") or saved["status"]!="completed":
                raise ServiceStop("previous_request_unresolved_or_failed",sent=True)
            raw=run/saved["response_path"]
            result=json.loads(raw.read_bytes())
            if result.get("id")!=saved.get("response_id") or result.get("usage")!=saved["usage"]:
                raise ValueError("Saved response differs from ledger")
            return saved, result
        if {e["step"] for e in own} != set(range(1,step)):
            raise BudgetStop("invalid_step_sequence")
        if count+64>cap:
            raise BudgetStop("input_limit")
        if time.monotonic() >= deadline:
            raise BudgetStop("case_wall_clock_before_dispatch")
        if any(e.get("contract_violations") for e in history):
            raise BudgetStop("provider_contract_review")
        budget=allowance(history)
        if budget["unknown_or_in_flight"]:
            raise BudgetStop("previous_unsettled_request")
        if budget["requests_left"]<1:
            raise BudgetStop("request_count_limit")
        reservation={"prompt_tokens":cap,"completion_tokens":outcap,"total_tokens":cap+outcap}
        reserved_total=budget["tokens_used_or_held"]+reservation["total_tokens"]
        if reserved_total>old.HARD:
            raise BudgetStop("hard_token_limit")
        if reserved_total>=old.REVIEW:
            raise BudgetStop("token_review_threshold")
        d=run/"online_raw"/key["case_id"]/key["arm_id"]/f"step-{step}"
        d.mkdir(exist_ok=True,parents=True)
        request_path=d/"request.json"
        if request_path.exists():
            if json.loads(request_path.read_bytes())!=body or (d/"response.json").exists():
                raise ValueError("Orphaned request or response differs from registration")
        else:
            publish_json_once(request_path,body)
        event={**key,"request_id":uuid.uuid4().hex,"step":step,"model":old.MODEL,"mode":"non_thinking",
               "input_sha256":digest,"counting_method":f"same pinned complete nonthinking Qwen template @{old.REV}, 64-token headroom",
               "counted_prompt_tokens":count,"reservation":reservation,"request_path":str(request_path.relative_to(run)),
               "method_version":CONFIG_VERSION,"previous_run_id":registered["previous_run_id"] if key["attempt"]==2 else None}
        old._append(run/"requests.jsonl",{**event,"event_type":"reserved","timestamp":now(),"status":"reserved",
                    "usage":None,"latency_ms":None})
        return event,None

def invoke(run,key,messages,api_key,registered,step,deadline):
    run=Path(run).resolve()
    if (run.parent!=EXP/"runs" or run.name!=key.get("run_id") or set(key)!=set(old.KEY_FIELDS)
        or key["protocol_version"]!=PROTO or key["exp_id"]!="E00-pilot" or registered.get("run_id")!=run.name
        or registered.get("method_version")!=CONFIG_VERSION or not re.fullmatch(r"[A-Za-z0-9_-]+",key["case_id"])
        or key["arm_id"] not in {"E-A1","E-F1"}):
        raise ValueError("Invalid E00 revision identity")
    count=old.count_prompt(messages)
    body=make_body(messages,key["arm_id"])
    with old._client(api_key) as client:
        event,saved=reserve_or_replay(run,key,step,body,count,registered,deadline)
        if saved is not None:
            return saved
        response_path=(run/event["request_path"]).with_name("response.json")
        started=time.monotonic()
        failure=None
        status_code=None
        result={}
        try:
            with old._wall_deadline(deadline-started):
                response=old._post(client,body)
                status_code=response.status_code
                try:
                    candidate=response.json()
                except ValueError:
                    candidate=None
                if isinstance(candidate,dict):
                    result=candidate
                    publish_json_once(response_path,result)
                if status_code!=200:
                    failure=f"http_{status_code}"
                elif candidate is None:
                    failure="non_json_response"
        except (requests.RequestException,TimeoutError) as exc:
            failure=type(exc).__name__
        usage=old._checked_usage(result)
        choices=result.get("choices") or []
        msg=choices[0].get("message",{}) if choices and isinstance(choices[0],dict) else {}
        problems=[]
        cap,outcap,_=LIMITS[key["arm_id"]]
        if usage is not None:
            if result.get("model")!=old.MODEL: problems.append("model_id_mismatch")
            if usage["prompt_tokens"]>cap or usage["completion_tokens"]>outcap: problems.append("per_request_limit_exceeded")
            if usage["prompt_tokens"]>count+64: problems.append("hosted_template_mismatch")
            details=usage.get("completion_tokens_details") or {}
            if (msg.get("reasoning_content") or details.get("reasoning_tokens",0) or
                re.search(r"<think>\s*[^<\s]",str(msg.get("content") or ""),re.I)):
                problems.append("reasoning_present")
        final={**event,"event_type":"settled" if usage is not None else "usage_unknown","usage":usage,
               "timestamp":now(),"latency_ms":round(1000*(time.monotonic()-started)),"http_status":status_code,
               "contract_violations":problems,"response_id":result.get("id"),
               "response_path":str(response_path.relative_to(run)) if response_path.is_file() else None,
               "hosted_minus_local_prompt":usage["prompt_tokens"]-count if usage else None,
               "status":failure or ("provider_contract_violation" if problems else "completed" if usage else "missing_usage")}
        with old._locked(run.parent):
            old._append(run/"requests.jsonl",final)
        if failure or usage is None or problems:
            raise ServiceStop(failure or ",".join(problems) or "missing_usage",sent=True)
        return result
