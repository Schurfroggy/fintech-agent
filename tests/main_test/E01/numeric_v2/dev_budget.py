"""Bound the separately authorized 12-case development validation."""
import sys
from dev_common import HERE, CONFIG
sys.path.insert(0, str(HERE.parents[1] / "compact-v4/recharge"))
from resume_policy import reviewed
from n01_online import BudgetStop

LIMITS = {"E-F1": (6500, 384, 1), "E-A1": (3500, 384, 3)}


def reservation_check(events, key, count, step):
    if key["experiment_id"] != "E-DEV-V2" or key["arm_id"] not in LIMITS or key["attempt"] != 1 or "-val-" not in key["case_id"]:
        raise BudgetStop("development_only")
    cap, output, steps = LIMITS[key["arm_id"]]
    if not 1 <= step <= steps:
        raise BudgetStop("step_limit")
    if count+64 > cap:
        raise BudgetStop("input_limit")
    if sum(reviewed(e) for e in events) != 1 or any(e["event_type"] != "settled" and not reviewed(e) for e in events):
        raise BudgetStop("unresolved_ledger")
    if any(e.get("contract_violations") for e in events):
        raise BudgetStop("provider_contract_violation")
    own = [e for e in events if e["experiment_id"] == "E-DEV-V2"]
    same = [e for e in own if e["case_id"] == key["case_id"] and e["arm_id"] == key["arm_id"]]
    if sorted(e["step"] for e in same) != list(range(1, step)) or any(e["run_id"] != key["run_id"] for e in same):
        raise BudgetStop("duplicate_step_or_case")
    if len(own) >= 48 or sum(e["arm_id"] == key["arm_id"] for e in own) >= 12*steps:
        raise BudgetStop("development_request_limit")
    def charge(e):
        return e["usage"]["total_tokens"] if e["event_type"] == "settled" else e["reservation"]["total_tokens"]
    if sum(map(charge, own))+cap+output > 222432:
        raise BudgetStop("development_token_limit")
    if len(events) >= CONFIG["budget_policy"]["max_new_calls"]:
        raise BudgetStop("global_request_limit")
    total = sum(map(charge, events))+cap+output
    if total > CONFIG["budget_policy"]["hard_tokens"]:
        raise BudgetStop("hard_token_limit")
    if total >= CONFIG["budget_policy"]["review_tokens"]:
        raise BudgetStop("review_threshold")
    return {"prompt_tokens": cap, "completion_tokens": output, "total_tokens": cap+output}
