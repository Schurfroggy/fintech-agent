import unittest
from batch_common import *
import batch_transport as t
import batch_budget as b


class BatchGateTests(unittest.TestCase):
    def setUp(self):
        self.events = [e for e in t.history() if e["experiment_id"] != EXPERIMENT]
        self.cases = rows(ORIGINAL / "cases.jsonl")
        c = next(c for c in self.cases if c["batch"] == 1 and c["kind"] == "numeric")
        self.key = {"experiment_id": EXPERIMENT, "case_id": c["case_id"], "arm_id": "E-F1", "attempt": 1, "run_id": "fixture"}

    def test_numeric_batch1_allowed(self):
        self.assertEqual(b.reservation_check(self.events, self.key, 100, 1)["total_tokens"], 6884)

    def test_later_batches_and_ie_forbidden(self):
        for c in self.cases:
            if c["batch"] != 1 or c["kind"] == "ie":
                with self.subTest(case=c["case_id"]), self.assertRaises(t.BudgetStop):
                    b.reservation_check(self.events, {**self.key, "case_id": c["case_id"]}, 100, 1)

    def test_no_retry(self):
        e = {**self.key, "step": 1, "event_type": "settled", "usage": {"total_tokens": 10}}
        with self.assertRaisesRegex(t.BudgetStop, "duplicate_step"):
            b.reservation_check(self.events+[e], self.key, 100, 1)

    def test_input_limit_preserved(self):
        with self.assertRaisesRegex(t.BudgetStop, "input_limit"):
            b.reservation_check(self.events, self.key, 6437, 1)

    def test_unknown_usage_stops(self):
        e = {**self.key, "step": 1, "event_type": "usage_unknown", "usage": None}
        with self.assertRaisesRegex(t.BudgetStop, "unresolved_ledger"):
            b.reservation_check(self.events+[e], self.key, 100, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
