"""Auditable, serial SiliconFlow transport for registered pilot conditions.

The caller supplies public benchmark messages and an already-loaded credential.
No dotenv access, automatic retries, SDK telemetry or configurable remote URL.
"""
import fcntl
import hashlib
import json
import os
import re
import signal
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import requests
from jinja2 import nodes
from jinja2.ext import Extension
from jinja2.sandbox import ImmutableSandboxedEnvironment
from tokenizers import Tokenizer

from prepare_n01_tokenizer import DEST, LOCAL, MODEL, REV
from protocol_guards import canonical_json, publish_json_once

ORIGIN = "https://api.siliconflow.cn/v1"
LIMITS = {"N-L": (3500, 480, 1), "N-H": (4000, 480, 1), "E-F1": (3000, 384, 1), "E-A1": (3500, 384, 3)}
REVIEW, HARD = 100_000, 190_000
KEY_FIELDS = ("protocol_version", "run_id", "exp_id", "case_id", "arm_id", "attempt")
ASSETS = {"chat_template.jinja":"af16f654968d47d09a6c604e00370b12dbc21f76456f59c9e98b82e84d9f6375",
          "tokenizer.json":"0997f410c57a1f4e53b09e4be8f4a172d90edd9564368fb0847030937229b9f3"}

class BudgetStop(Exception):
    """Nothing sent. The original sample remains in the planned denominator."""
    sent = False
    def __init__(self, code):
        super().__init__(code)
        self.code = code

class ServiceStop(Exception):
    def __init__(self, code, *, sent):
        super().__init__(code)
        self.code = code
        self.sent = sent

class GenerationBlock(Extension):
    # Hugging Face's generation block marks token ranges for an optional assistant
    # mask. Without a mask, its rendered content is exactly the body.
    tags = {"generation"}
    def parse(self, parser):
        next(parser.stream)
        body = parser.parse_statements(("name:endgeneration",),drop_needle=True)
        return nodes.CallBlock(self.call_method("_body"),[],[],body)
    def _body(self, caller):
        return caller()

@lru_cache(maxsize=1)
def _tokenizer():
    for name, checksum in ASSETS.items():
        if hashlib.sha256((DEST/name).read_bytes()).hexdigest() != checksum:
            raise ValueError("Unverified tokenizer asset: " + name)
    def reject(msg):
        raise ValueError(msg)
    env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True,extensions=[GenerationBlock,"jinja2.ext.loopcontrols"])
    env.globals["raise_exception"] = reject
    template = env.from_string((DEST/"chat_template.jinja").read_text())
    return Tokenizer.from_file(str(DEST/"tokenizer.json")), template

def count_prompt(messages):
    if not messages or any(set(m) != {"role","content"} or m["role"] not in {"system","user","assistant"}
                           or not isinstance(m["content"], str) for m in messages):
        raise ValueError("Only explicit plain-text messages can be counted")
    tokenizer, template = _tokenizer()
    text = template.render(messages=messages, add_generation_prompt=True, enable_thinking=False)
    return len(tokenizer.encode(text, add_special_tokens=False).ids)

def _client(api_key):
    if not api_key or any(ch.isspace() for ch in api_key):
        raise ServiceStop("missing_or_invalid_local_credential",sent=False)
    session = requests.Session()
    session.trust_env = False
    session.headers["Authorization"] = "Bearer " + api_key
    return session

def check_model(api_key):
    """Zero-inference model availability check. Only the registered ID is returned."""
    with _client(api_key) as c:
        try:
            r = c.get(ORIGIN + "/models", allow_redirects=False, timeout=(8,15))
        except requests.RequestException as exc:
            raise ServiceStop("model_registry_" + type(exc).__name__,sent=False) from None
        if r.status_code != 200:
            raise ServiceStop(f"model_registry_http_{r.status_code}",sent=False)
        if not any(row.get("id") == MODEL for row in r.json().get("data",[])):
            raise ServiceStop("model_not_in_account_registry",sent=False)
        return {"endpoint":ORIGIN + "/models","model":MODEL,"available":True}

def _append(path, event):
    with path.open("a",encoding="utf-8",newline="\n") as writer:
        writer.write(canonical_json(event)+"\n")
        writer.flush()
        os.fsync(writer.fileno())

def _history(root):
    requests_by_id = {}
    for log in sorted(root.glob("*/requests.jsonl")):
        for line in log.read_text(encoding="utf-8").splitlines():
            e = json.loads(line)
            rid = e["request_id"]
            if e["event_type"] == "reserved":
                if rid in requests_by_id:
                    raise ValueError("Duplicate reservation")
                requests_by_id[rid] = e
            elif e["event_type"] in {"usage_unknown","settled"}:
                old = requests_by_id[rid]
                if old["event_type"] != "reserved" and not (old["event_type"] == "usage_unknown" and e["event_type"] == "settled"):
                    raise ValueError("Duplicate terminal event")
                if any(old[k] != e[k] for k in (*KEY_FIELDS, "input_sha256", "step", "reservation")):
                    raise ValueError("Reservation identity changed")
                requests_by_id[rid] = e
            else:
                raise ValueError("Unknown request event")
    return list(requests_by_id.values())

@contextmanager
def _locked(runs):
    with (runs/".pilot-budget.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)

def _reserve(runs, run, key, body, count, step):
    input_cap, output_cap, max_steps = LIMITS[key["arm_id"]]
    if not 1 <= step <= max_steps:
        raise BudgetStop("step_limit")
    if count + 64 > input_cap:
        raise BudgetStop("input_limit")
    with _locked(runs):
        history = _history(runs)
        if any(e.get("contract_violations") for e in history):
            raise BudgetStop("provider_contract_review")
        active = [e for e in history if e["event_type"] == "reserved"]
        if active:
            raise BudgetStop("previous_in_flight_or_interrupted")
        same_case = [e for e in history if (e["exp_id"],e["case_id"],e["arm_id"]) ==
                     (key["exp_id"],key["case_id"],key["arm_id"])]
        if step != len(same_case)+1 or any(e["event_type"] != "settled" for e in same_case):
            raise BudgetStop("duplicate_step_or_unresolved_case")
        if len(history)>=48 or sum(e["exp_id"]==key["exp_id"] for e in history) >= (16 if key["exp_id"]=="N01-pilot" else 32):
            raise BudgetStop("request_count_limit")
        used = sum(e["usage"]["total_tokens"] if e["event_type"]=="settled" else
                   e["reservation"]["total_tokens"] for e in history)
        total = input_cap+output_cap
        if used+total > HARD:
            raise BudgetStop("hard_token_limit")
        if used+total >= REVIEW:
            raise BudgetStop("token_review_threshold")
        now = datetime.now(timezone.utc).isoformat()
        raw = run/"online_raw"/key["case_id"]/key["arm_id"]/f"step-{step}"
        raw.mkdir(parents=True,exist_ok=False)
        publish_json_once(raw/"request.json",body)
        common = {**key,"request_id":uuid.uuid4().hex,"step":step,"model":MODEL,"mode":"non_thinking",
                  "input_sha256":hashlib.sha256(canonical_json(body).encode()).hexdigest(),
                  "counting_method":f"Qwen tokenizer + complete non-thinking Jinja template @{REV}",
                  "counted_prompt_tokens":count, "reservation":{"prompt_tokens":input_cap,
                      "completion_tokens":output_cap, "total_tokens":total},
                  "request_path":str((raw/"request.json").relative_to(run))}
        _append(run/"requests.jsonl",{**common,"event_type":"reserved","timestamp":now,"status":"reserved",
               "usage":None,"latency_ms":None})
        return raw, common

def _checked_usage(result):
    u = result.get("usage")
    if not isinstance(u,dict) or any(type(u.get(k)) is not int or u[k]<0 for k in ("prompt_tokens","completion_tokens","total_tokens")):
        return None
    # Keep the provider's full breakdown; reasoning tokens are a component of completion.
    if u["total_tokens"] != u["prompt_tokens"]+u["completion_tokens"]:
        return None
    return u

@contextmanager
def _wall_deadline(seconds):
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("Run the serial pilot driver on the main thread")
    def expired(*args):
        raise TimeoutError("case_wall_clock_limit")
    old = signal.getsignal(signal.SIGALRM)
    signal.signal(signal.SIGALRM,expired)
    old_timer = signal.setitimer(signal.ITIMER_REAL,max(0.001,seconds))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL,*old_timer)
        signal.signal(signal.SIGALRM,old)

def _post(client, body):
    return client.post(ORIGIN+"/chat/completions",json=body,timeout=(10,120),allow_redirects=False)

def invoke(run, key, messages, api_key, *, step=1, deadline=None):
    run = Path(run).resolve()
    if run.parent != LOCAL/"runs" or not run.is_dir() or run.name!=key.get("run_id"):
        raise ValueError("Expected registered local run directory")
    if set(key)!=set(KEY_FIELDS) or key["protocol_version"]!="finreader-pilot/1.0" or key["attempt"]!=1:
        raise ValueError("Invalid preregistered request key")
    arm = key["arm_id"]
    if (arm not in LIMITS or not re.fullmatch(r"[A-Za-z0-9_.-]+",key["case_id"]) or
            key["case_id"] in {".",".."} or key["exp_id"] != ("N01-pilot" if arm.startswith("N-") else "E00-pilot")):
        raise ValueError("Unexpected condition or case identifier")
    if threading.current_thread() is not threading.main_thread():
        raise ValueError("Main-thread serial dispatch required")
    count = count_prompt(messages)
    body = {"model":MODEL,"messages":messages,"stream":False,"enable_thinking":False,
            "temperature":0.2,"top_p":0.95,"max_tokens":LIMITS[arm][1]}
    # Inference-service handoff and all response IO fit the caller's remaining case window.
    remain = 300 if deadline is None else min(300,deadline-time.monotonic())
    if remain <= 0:
        raise BudgetStop("case_wall_clock_before_dispatch")
    with _client(api_key) as client:
        raw, event = _reserve(run.parent,run,key,body,count,step)
        t = time.monotonic()
        result, status_code, failure = {}, None, None
        try:
            with _wall_deadline(remain):
                response = _post(client,body)
                status_code = response.status_code
                # Store JSON responses only; credentials, request headers and HTML proxy pages are never saved.
                try:
                    result = response.json()
                except ValueError:
                    failure = "non_json_response"
                if isinstance(result,dict) and result:
                    publish_json_once(raw/"response.json",result)
                else:
                    result = {}
                if status_code != 200:
                    failure = f"http_{status_code}"
        except (requests.RequestException, TimeoutError) as exc:
            failure = type(exc).__name__
        usage = _checked_usage(result)
        message = ((result.get("choices") or [{}])[0] or {}).get("message") or {}
        problems = []
        if usage is not None:
            if result.get("model") != MODEL:
                problems.append("model_id_mismatch")
            if usage["prompt_tokens"] > LIMITS[arm][0] or usage["completion_tokens"]>LIMITS[arm][1]:
                problems.append("per_request_limit_exceeded")
            if (message.get("reasoning_content") or (usage.get("completion_tokens_details") or {}).get("reasoning_tokens",0) or
                    re.search(r"<think>\s*[^<\s]",str(message.get("content") or ""),re.I)):
                problems.append("reasoning_present")
            # An unexpectedly long hosted template invalidates the local counter as an input bound.
            if usage["prompt_tokens"] > count+64:
                problems.append("hosted_template_mismatch")
        event.update(event_type="settled" if usage is not None else "usage_unknown",usage=usage,
            timestamp=datetime.now(timezone.utc).isoformat(),latency_ms=round(1000*(time.monotonic()-t)),
            status=failure or ("provider_contract_violation" if problems else "completed" if usage else "missing_usage"),
            response_id=result.get("id"),http_status=status_code,contract_violations=problems,
            hosted_minus_local_prompt=(usage["prompt_tokens"]-count) if usage else None,
            response_path=str((raw/"response.json").relative_to(run)) if (raw/"response.json").is_file() else None)
        with _locked(run.parent):
            _append(run/"requests.jsonl",event)
        if failure or usage is None or problems:
            raise ServiceStop(failure or ",".join(problems) or "missing_usage",sent=True)
        return result
