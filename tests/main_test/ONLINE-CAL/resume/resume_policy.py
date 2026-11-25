"""One explicitly authorized HTTP402 retry; retain its full unknown reservation."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "online"))
import transport
from online_common import CONFIG

REVIEWED_ID = "f6a83c74aa3b4a59a8816355ad8b6bb8"
PARENT_ID = "ONLINE-CAL-compact-v4-20261124T160218605067Z"
CASE_ID = "n01-e48b980702456b14"


def reviewed(e):
    return (e.get("request_id") == REVIEWED_ID and e.get("run_id") == PARENT_ID
            and e.get("case_id") == CASE_ID and e.get("arm_id") == "N-H"
            and e.get("step") == 1 and e.get("event_type") == "usage_unknown"
            and e.get("http_status") == 402 and e.get("status") == "http_402"
            and e.get("usage") is None and not e.get("contract_violations")
            and e.get("reservation") == {"prompt_tokens": 4000, "completion_tokens": 480, "total_tokens": 4480})


def reservation_check(events, key, count, step):
    cap, output, steps = transport.LIMITS[key["arm_id"]]
    if not 1 <= step <= steps:
        raise transport.BudgetStop("step_limit")
    if count + 64 > cap:
        raise transport.BudgetStop("input_limit")
    exempt = [e for e in events if reviewed(e)]
    if len(exempt) != 1:
        raise transport.BudgetStop("reviewed_http402_receipt_missing_or_changed")
    active = [e for e in events if not reviewed(e)]
    if any(e["event_type"] != "settled" for e in active):
        raise transport.BudgetStop("unresolved_current_ledger")
    if any(e.get("contract_violations") for e in events):
        raise transport.BudgetStop("provider_contract_review")
    same = [e for e in active if all(e[k] == key[k] for k in ("experiment_id", "case_id", "arm_id"))]
    if len(same) + 1 != step:
        raise transport.BudgetStop("duplicate_step_or_case")
    cal = [e for e in events if e["experiment_id"] == "ONLINE-CAL"]
    if key["experiment_id"] != "ONLINE-CAL" or key["arm_id"] not in transport.CAL_ARM_CAP:
        raise transport.BudgetStop("experiment_not_authorized")
    # The failed request counts towards the original 12-call and 53,992-token
    # ceilings. Only its one explicitly authorized condition may restart.
    if len(cal) >= 12 or sum(e["arm_id"] == key["arm_id"] and e["experiment_id"] == "ONLINE-CAL" for e in active) >= transport.CAL_ARM_CAP[key["arm_id"]]:
        raise transport.BudgetStop("calibration_request_limit")
    def charged(e):
        return e["usage"]["total_tokens"] if e["event_type"] == "settled" else e["reservation"]["total_tokens"]
    if sum(map(charged, cal)) + cap + output > 53992:
        raise transport.BudgetStop("calibration_token_limit")
    policy = CONFIG["budget_policy"]
    if len(events) >= policy["max_new_calls"]:
        raise transport.BudgetStop("global_request_limit")
    if sum(map(charged, events)) + cap + output > policy["hard_tokens"]:
        raise transport.BudgetStop("hard_token_limit")
    if sum(map(charged, events)) + cap + output >= policy["review_tokens"]:
        raise transport.BudgetStop("token_review_threshold")
    return {"prompt_tokens": cap, "completion_tokens": output, "total_tokens": cap + output}
