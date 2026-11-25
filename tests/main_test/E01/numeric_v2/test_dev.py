import copy
import unittest
from dev_common import *
import dev_transport as t
import dev_budget as b


class GateTests(unittest.TestCase):
    def setUp(self):
        self.events = t.history()
        self.key = {"experiment_id": "E-DEV-V2", "case_id": "numeric-val-fixture", "arm_id": "E-F1", "attempt": 1, "run_id": "fixture"}

    def test_dev_and_limits(self):
        self.assertEqual(b.reservation_check(self.events, self.key, 100, 1)["total_tokens"], 6884)
        with self.assertRaisesRegex(t.BudgetStop, "input_limit"):
            b.reservation_check(self.events, self.key, 6437, 1)

    def test_formal_cases_and_other_experiment_forbidden(self):
        for key in [{**self.key, "case_id": "numeric-test-1"}, {**self.key, "experiment_id": "E01"}, {**self.key, "attempt": 2}]:
            with self.assertRaisesRegex(t.BudgetStop, "development_only"):
                b.reservation_check(self.events, key, 100, 1)

    def test_no_retry_or_unknown_usage_bypass(self):
        e = {**self.key, "step": 1, "event_type": "settled", "usage": {"total_tokens": 100}, "contract_violations": []}
        with self.assertRaisesRegex(t.BudgetStop, "duplicate_step"):
            b.reservation_check(self.events+[e], self.key, 100, 1)
        e.update(event_type="usage_unknown", usage=None)
        with self.assertRaisesRegex(t.BudgetStop, "unresolved_ledger"):
            b.reservation_check(self.events+[e], self.key, 100, 1)

    def test_historical_formal_gate_unchanged(self):
        before = json.loads((HERE / "before.json").read_text())
        self.assertEqual(digest(STATE), before["files"][str(STATE.relative_to(ROOT))])
        self.assertEqual(json.loads(STATE.read_text())["status"], "needs_review")


if __name__ == "__main__":
    unittest.main(verbosity=2)
