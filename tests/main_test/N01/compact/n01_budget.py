"""N01 budget: 120 first requests, no retries, preserve reviewed historical hold."""
import sys
from pathlib import Path
from n01_common import CONFIG, DESIGN
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "recharge"))
from resume_policy import reviewed
from n01_online import BudgetStop

LIMITS = {a["id"]: (a["input_cap"], a["output_cap"]) for a in DESIGN["arms"] if a["id"] in {"N-L", "N-H"}}


def reservation_check(events, key, count, step):
    if key["experiment_id"] != "N01" or key["arm_id"] not in LIMITS or key["attempt"] != 1:
        raise BudgetStop("experiment_or_attempt_not_authorized")
    if step != 1:
        raise BudgetStop("step_limit")
    cap, output = LIMITS[key["arm_id"]]
    if count + 64 > cap:
        raise BudgetStop("input_limit")
    if sum(reviewed(e) for e in events) != 1:
        raise BudgetStop("accepted_historical_hold_changed")
    if any(e["event_type"] != "settled" and not reviewed(e) for e in events):
        raise BudgetStop("unresolved_current_ledger")
    if any(e.get("contract_violations") for e in events):
        raise BudgetStop("provider_contract_review")
    own = [e for e in events if e["experiment_id"] == "N01"]
    if any(e["case_id"] == key["case_id"] and e["arm_id"] == key["arm_id"] for e in own):
        raise BudgetStop("duplicate_case_no_automatic_retry")
    if len(own) >= 120 or sum(e["arm_id"] == key["arm_id"] for e in own) >= 60:
        raise BudgetStop("N01_request_limit")
    def charge(e):
        return e["usage"]["total_tokens"] if e["event_type"] == "settled" else e["reservation"]["total_tokens"]
    if sum(map(charge, own)) + cap + output > 507600:
        raise BudgetStop("N01_token_limit")
    budget = CONFIG["budget_policy"]
    if len(events) >= budget["max_new_calls"]:
        raise BudgetStop("global_request_limit")
    total = sum(map(charge, events)) + cap + output
    if total > budget["hard_tokens"]:
        raise BudgetStop("hard_token_limit")
    if total >= budget["review_tokens"]:
        raise BudgetStop("token_review_threshold")
    return {"prompt_tokens": cap, "completion_tokens": output, "total_tokens": cap + output}
