"""480 first-attempt E01 requests, fixed per-arm bounds, no automatic retries."""
import sys
from pathlib import Path
from e01_common import CONFIG, DESIGN
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "recharge"))
from resume_policy import reviewed
from n01_online import BudgetStop

LIMITS = {a["id"]: (a["input_cap"], a["output_cap"], a["max_calls"])
          for a in DESIGN["arms"] if a["id"] in {"E-F1", "E-A1"}}


def charge(e):
    return e["usage"]["total_tokens"] if e["event_type"] == "settled" else e["reservation"]["total_tokens"]


def reservation_check(events, key, count, step):
    if key["experiment_id"] != "E01" or key["arm_id"] not in LIMITS or key["attempt"] != 1:
        raise BudgetStop("experiment_or_attempt_not_authorized")
    cap, output, steps = LIMITS[key["arm_id"]]
    if not 1 <= step <= steps:
        raise BudgetStop("step_limit")
    if count + 64 > cap:
        raise BudgetStop("input_limit")
    if sum(reviewed(e) for e in events) != 1:
        raise BudgetStop("accepted_historical_hold_changed")
    if any(e["event_type"] != "settled" and not reviewed(e) for e in events):
        raise BudgetStop("unresolved_current_ledger")
    if any(e.get("contract_violations") for e in events):
        raise BudgetStop("provider_contract_review")
    own = [e for e in events if e["experiment_id"] == "E01"]
    same = [e for e in own if e["case_id"] == key["case_id"] and e["arm_id"] == key["arm_id"]]
    if sorted(e["step"] for e in same) != list(range(1, step)) or any(e["run_id"] != key["run_id"] for e in same):
        raise BudgetStop("duplicate_step_or_case")
    if len(own) >= 480 or sum(e["arm_id"] == key["arm_id"] for e in own) >= 120 * steps:
        raise BudgetStop("E01_request_limit")
    if sum(map(charge, own)) + cap + output > 2224320:
        raise BudgetStop("E01_token_limit")
    budget = CONFIG["budget_policy"]
    if len(events) >= budget["max_new_calls"]:
        raise BudgetStop("global_request_limit")
    # Legacy pilot is separately reported under the frozen design. Its unknown
    # reservation is never cleared; compact-v4 totals include the reviewed 402.
    total = sum(map(charge, events)) + cap + output
    if total > budget["hard_tokens"]:
        raise BudgetStop("hard_token_limit")
    if total >= budget["review_tokens"]:
        raise BudgetStop("token_review_threshold")
    return {"prompt_tokens": cap, "completion_tokens": output, "total_tokens": cap + output}
