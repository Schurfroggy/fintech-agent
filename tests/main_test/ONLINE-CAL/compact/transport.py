"""Serial, zero-retry compact-v4 transport with atomic pessimistic reservations.

The frozen pilot tokenizer and low-level HTTP helpers are reused read-only.
No old budget constants or old request limits are patched.
"""
import fcntl
import json
import re
import threading
import time
import uuid
from contextlib import contextmanager

from online_common import CONFIG, DESIGN, ONLINE_ROOT, PROTOCOL, append, dump, fingerprint, now, rows, verify_frozen
import n01_online as legacy

BudgetStop, ServiceStop = legacy.BudgetStop, legacy.ServiceStop
LIMITS = {a["id"]: (a["input_cap"], a["output_cap"], a["max_calls"]) for a in DESIGN["arms"] if a["model"]}
MODEL = CONFIG["model"]["model"]
CAL_ARM_CAP = {"N-L": 2, "N-H": 2, "E-F1": 2, "E-A1": 6}


@contextmanager
def locked(root):
    with (root / ".online-budget.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def history(root=None):
    root = ONLINE_ROOT if root is None else root
    events = {}
    for path in sorted(root.glob("*/*/requests.jsonl")):
        for e in rows(path):
            rid = e["request_id"]
            if e["event_type"] == "reserved":
                assert rid not in events
            else:
                old = events[rid]
                assert old["event_type"] == "reserved" and e["event_type"] in {"settled", "usage_unknown"}
                assert all(old[k] == e[k] for k in ("run_id", "experiment_id", "case_id", "arm_id", "attempt", "step", "reservation", "input_sha256"))
            events[rid] = e
    return list(events.values())


def reservation_check(events, key, count, step):
    arm = key["arm_id"]
    cap, output, steps = LIMITS[arm]
    if not 1 <= step <= steps:
        raise BudgetStop("step_limit")
    if count + 64 > cap:
        raise BudgetStop("input_limit")
    if any(e["event_type"] != "settled" for e in events):
        raise BudgetStop("unresolved_current_ledger")
    if any(e.get("contract_violations") for e in events):
        raise BudgetStop("provider_contract_review")
    same = [e for e in events if all(e[k] == key[k] for k in ("experiment_id", "case_id", "arm_id"))]
    if len(same) + 1 != step:
        raise BudgetStop("duplicate_step_or_case")
    this_exp = [e for e in events if e["experiment_id"] == key["experiment_id"]]
    if key["experiment_id"] != "ONLINE-CAL" or arm not in CAL_ARM_CAP:
        raise BudgetStop("experiment_not_authorized")
    if len(this_exp) >= 12 or sum(e["arm_id"] == arm for e in this_exp) >= CAL_ARM_CAP[arm]:
        raise BudgetStop("calibration_request_limit")
    policy = CONFIG["budget_policy"]
    used = sum(e["usage"]["total_tokens"] for e in events)
    cal_used = sum(e["usage"]["total_tokens"] for e in this_exp)
    if cal_used + cap + output > 53992:
        raise BudgetStop("calibration_token_limit")
    if len(events) >= policy["max_new_calls"]:
        raise BudgetStop("global_request_limit")
    if used + cap + output > policy["hard_tokens"]:
        raise BudgetStop("hard_token_limit")
    if used + cap + output >= policy["review_tokens"]:
        raise BudgetStop("token_review_threshold")
    return {"prompt_tokens": cap, "completion_tokens": output, "total_tokens": cap + output}


def make_body(messages, arm):
    p = CONFIG["model"]
    body = {"model": MODEL, "messages": messages, "stream": False, "enable_thinking": False,
            "temperature": p["temperature"], "top_p": p["top_p"], "max_tokens": LIMITS[arm][1]}
    if arm.startswith("E-"):
        body["response_format"] = {"type": "json_object"}
    return body


def invoke(run, key, messages, api_key, *, step=1, deadline=None):
    verify_frozen(run)
    assert key["run_id"] == run.name and key["protocol_version"] == PROTOCOL and key["attempt"] == 1
    assert run.parent == ONLINE_ROOT / "ONLINE-CAL"
    assert threading.current_thread() is threading.main_thread()
    assert re.fullmatch(r"[A-Za-z0-9_-]+", key["case_id"])
    count = legacy.count_prompt(messages)
    body = make_body(messages, key["arm_id"])
    remaining = 420 if deadline is None else min(420, deadline - time.monotonic())
    if remaining <= 0:
        raise BudgetStop("case_wall_clock_before_dispatch")
    with legacy._client(api_key) as client:
        with locked(ONLINE_ROOT):
            reservation = reservation_check(history(), key, count, step)
            raw = run / "online_raw" / key["case_id"] / key["arm_id"] / f"step-{step}"
            raw.mkdir(parents=True)
            dump(raw / "request.json", body)
            event = {**key, "request_id": uuid.uuid4().hex, "step": step, "model": MODEL,
                     "mode": "non_thinking", "input_sha256": fingerprint(body),
                     "counted_prompt_tokens": count, "counting_method": "Pinned Qwen tokenizer, nonthinking template, 64-token headroom",
                     "reservation": reservation, "request_path": str((raw / "request.json").relative_to(run))}
            append(run / "requests.jsonl", {**event, "event_type": "reserved", "timestamp": now(),
                                           "status": "reserved", "usage": None, "latency_ms": None})
        started = time.monotonic()
        result, failure, http = {}, None, None
        try:
            with legacy._wall_deadline(remaining):
                response = legacy._post(client, body)
                http = response.status_code
                try:
                    value = response.json()
                    if isinstance(value, dict):
                        result = value
                        dump(raw / "response.json", result)
                    else:
                        failure = "non_object_response"
                except ValueError:
                    failure = "non_json_response"
                if http != 200:
                    failure = f"http_{http}"
        except (legacy.requests.RequestException, TimeoutError) as exc:
            failure = type(exc).__name__
        usage = legacy._checked_usage(result)
        problems = []
        if usage is not None:
            message = ((result.get("choices") or [{}])[0] or {}).get("message") or {}
            if result.get("model") != MODEL:
                problems.append("model_id_mismatch")
            if any(usage[k] > reservation[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")):
                problems.append("per_request_limit_exceeded")
            if usage["prompt_tokens"] > count + 64:
                problems.append("hosted_template_mismatch")
            if (message.get("reasoning_content") or (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
                    or re.search(r"<think>\s*[^<\s]", str(message.get("content") or ""), re.I)):
                problems.append("reasoning_present")
        event.update(event_type="settled" if usage is not None else "usage_unknown", usage=usage,
                     timestamp=now(), latency_ms=round((time.monotonic() - started) * 1000),
                     status=failure or ("provider_contract_violation" if problems else "completed" if usage else "missing_usage"),
                     response_id=result.get("id"), http_status=http, contract_violations=problems,
                     hosted_minus_local_prompt=usage["prompt_tokens"] - count if usage else None,
                     response_path=str((raw / "response.json").relative_to(run)) if (raw / "response.json").exists() else None)
        with locked(ONLINE_ROOT):
            append(run / "requests.jsonl", event)
        if failure or usage is None or problems:
            raise ServiceStop(failure or ",".join(problems) or "missing_usage", sent=True)
        return result
