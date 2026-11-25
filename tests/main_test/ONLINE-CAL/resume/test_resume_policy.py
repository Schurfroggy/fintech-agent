"""Failure-path tests for the reviewed recharge continuation; no network."""
import unittest
from unittest.mock import patch
import resume_policy as p


def prior():
    return {"request_id": p.REVIEWED_ID, "run_id": p.PARENT_ID, "case_id": p.CASE_ID, "arm_id": "N-H",
            "experiment_id": "ONLINE-CAL", "step": 1, "event_type": "usage_unknown", "http_status": 402,
            "status": "http_402", "usage": None, "contract_violations": [],
            "reservation": {"prompt_tokens": 4000, "completion_tokens": 480, "total_tokens": 4480}}


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.key = {"experiment_id": "ONLINE-CAL", "case_id": p.CASE_ID, "arm_id": "N-H"}

    def test_reviewed_retry_allowed(self):
        self.assertEqual(p.reservation_check([prior()], self.key, 100, 1)["total_tokens"], 4480)

    def test_second_unknown_blocks(self):
        with self.assertRaisesRegex(p.transport.BudgetStop, "unresolved_current_ledger"):
            p.reservation_check([prior(), {**prior(), "request_id": "new"}], self.key, 100, 1)

    def test_reviewed_amount_not_released(self):
        with patch.dict(p.CONFIG["budget_policy"], hard_tokens=8959):
            with self.assertRaisesRegex(p.transport.BudgetStop, "hard_token_limit"):
                p.reservation_check([prior()], self.key, 100, 1)

    def test_inflight_not_exempt(self):
        with self.assertRaises(p.transport.BudgetStop):
            p.reservation_check([{**prior(), "event_type": "reserved"}], self.key, 100, 1)

    def test_successful_condition_never_repeated(self):
        e = {**prior(), "request_id": "new", "event_type": "settled", "usage": {"total_tokens": 100}}
        with self.assertRaisesRegex(p.transport.BudgetStop, "duplicate_step_or_case"):
            p.reservation_check([prior(), e], self.key, 100, 1)

    def test_old_failure_counts_toward_call_limit(self):
        active = [{**prior(), "request_id": str(i), "case_id": str(i), "arm_id": "E-A1", "event_type": "settled", "usage": {"total_tokens": 100}} for i in range(11)]
        with self.assertRaisesRegex(p.transport.BudgetStop, "calibration_request_limit"):
            p.reservation_check([prior(), *active], self.key, 100, 1)

    def test_old_unknown_counts_toward_calibration_cap(self):
        e = {**prior(), "request_id": "new", "case_id": "other", "arm_id": "N-L", "event_type": "settled", "usage": {"total_tokens": 45033}}
        with self.assertRaisesRegex(p.transport.BudgetStop, "calibration_token_limit"):
            p.reservation_check([prior(), e], self.key, 100, 1)


if __name__ == "__main__":
    unittest.main()
