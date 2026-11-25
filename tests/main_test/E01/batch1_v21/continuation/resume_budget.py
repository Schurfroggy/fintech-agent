"""Only first-batch numeric cases; IE exact-request reuse spends no new tokens."""
from resume_common import *
sys.path.insert(0, str(HERE.parent / "recharge"))
from resume_policy import reviewed
from n01_online import BudgetStop
LIMITS = {"E-F1": (6500, 384, 1), "E-A1": (3500, 384, 3)}


def reservation_check(events, key, count, step):
    allowed = {c["case_id"] for c in rows(ORIGINAL / "cases.jsonl") if c["batch"] == 1 and c["kind"] == "numeric"}
    if key["experiment_id"] != EXPERIMENT or key["case_id"] not in allowed or key["arm_id"] not in LIMITS or key["attempt"] != 1:
        raise BudgetStop("batch1_numeric_only")
    cap, output, steps = LIMITS[key["arm_id"]]
    if not 1 <= step <= steps:
        raise BudgetStop("step_limit")
    if count+64 > cap:
        raise BudgetStop("input_limit")
    receipt=json.loads((HERE/"receipt.json").read_text())
    assert [key["case_id"],key["arm_id"]] in receipt["allowed_conditions"]
    holds=[e for e in events if e["request_id"]==receipt["reviewed_hold"]["request_id"]]
    assert holds==[receipt["reviewed_hold"]]
    if sum(reviewed(e) for e in events) != 1 or any(e["event_type"] != "settled" and not reviewed(e) and e not in holds for e in events):
        raise BudgetStop("unresolved_ledger")
    if any(e.get("contract_violations") for e in events):
        raise BudgetStop("provider_contract_violation")
    own = [e for e in events if e["experiment_id"] == EXPERIMENT]
    same = [e for e in own if e["case_id"] == key["case_id"] and e["arm_id"] == key["arm_id"]]
    if sorted(e["step"] for e in same) != list(range(1, step)) or any(e["run_id"] != key["run_id"] for e in same):
        raise BudgetStop("duplicate_step_or_case")
    if len(own) >= 80 or sum(e["arm_id"] == key["arm_id"] for e in own) >= 20*steps:
        raise BudgetStop("batch_request_limit")
    def charge(e):
        return e["usage"]["total_tokens"] if e["event_type"] == "settled" else e["reservation"]["total_tokens"]
    if sum(map(charge, own))+cap+output > 370720:
        raise BudgetStop("batch_token_limit")
    if len(events) >= CONFIG["budget_policy"]["max_new_calls"]:
        raise BudgetStop("global_request_limit")
    total = sum(map(charge, events))+cap+output
    if total > CONFIG["budget_policy"]["hard_tokens"]:
        raise BudgetStop("hard_token_limit")
    if total >= CONFIG["budget_policy"]["review_tokens"]:
        raise BudgetStop("review_threshold")
    return {"prompt_tokens": cap, "completion_tokens": output, "total_tokens": cap+output}
