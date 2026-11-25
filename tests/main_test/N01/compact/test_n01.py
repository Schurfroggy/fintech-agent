"""Offline checks of failures, uncertainty, budget and calibrated transport reuse."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from contextlib import nullcontext
from types import SimpleNamespace
import tempfile

from n01_common import LOCAL, PROTOCOL, CONFIG
import n01_statistics as stats
import n01_budget as budget
import n01_transport as transport
from build_transport import adapted


def held():
    return {"request_id": "f6a83c74aa3b4a59a8816355ad8b6bb8", "run_id": "ONLINE-CAL-compact-v4-20261124T160218605067Z",
            "experiment_id": "ONLINE-CAL", "case_id": "n01-e48b980702456b14", "arm_id": "N-H", "step": 1,
            "event_type": "usage_unknown", "http_status": 402, "status": "http_402", "usage": None,
            "contract_violations": [], "reservation": {"prompt_tokens": 4000, "completion_tokens": 480, "total_tokens": 4480}}


def event(cid="other", arm="N-L", tokens=100):
    return {"experiment_id": "N01", "case_id": cid, "arm_id": arm, "event_type": "settled",
            "usage": {"total_tokens": tokens}, "contract_violations": []}


def fixture(verdicts, errors, companies=None, statuses=None):
    references, predictions = [], []
    for i, truth in enumerate(errors):
        issuer = (companies or [str(j) for j in range(len(errors))])[i]
        references.append({"case_id": str(i), "issuer_id": issuer, "has_error": truth,
                           "stratum": "AE" if truth else "clean", "error_location": "balance_sheet.current_year.total_assets" if truth else None})
        for arm in stats.ARMS:
            status = statuses[i] if statuses else "completed"
            result = {"verdict": verdicts[i], "affected_targets": [], "evidence_ids": [], "rule_ids": []} if status == "completed" else None
            predictions.append({"protocol_version": PROTOCOL, "run_id": "fixture", "experiment_id": "N01", "case_id": str(i),
                                "issuer_id": issuer, "arm_id": arm, "attempt": 1, "status": status, "result": result,
                                "tokens": 0, "model_calls": 0, "error_code": None})
    return references, predictions


class ScoringTests(unittest.TestCase):
    def score(self, *args, **kwargs):
        return stats.score_cases(*fixture(*args, **kwargs))

    def test_known_confusion_matrix(self):
        r = stats.totals([x for x in self.score(["difference", "no_difference", "difference", "no_difference"], [True, True, False, False]) if x["arm_id"] == "N-L"])
        self.assertEqual([r[k] for k in ["TP", "FP", "FN", "TN"]], [1, 1, 1, 1])
        self.assertEqual(r["f1"], .5)
        self.assertEqual(r["fpr"], .5)

    def test_clean_review_is_not_true_negative(self):
        r = stats.totals(self.score(["review"], [False]))
        self.assertEqual(r["TN"], 0)
        self.assertIsNone(r["fpr"])
        self.assertEqual((r["fpr_identification_lower"], r["fpr_identification_upper"]), (0, 1))

    def test_failed_error_is_false_negative(self):
        r = stats.totals(self.score([None], [True], statuses=["timeout"]))
        self.assertEqual(r["FN"], 3)
        self.assertEqual(r["f1"], 0)

    def test_unexecuted_clean_keeps_denominator(self):
        r = stats.totals(self.score([None], [False], statuses=["not_run"]))
        self.assertEqual(r["U_clean"], r["n_clean"])
        self.assertEqual(r["TN"], 0)

    def test_case_alarm_not_target_localization(self):
        r = self.score(["difference"], [True])[0]
        self.assertEqual(r["TP"], 1)
        self.assertFalse(r["target_hit"])

    def test_duplicate_prediction_rejected(self):
        refs, pp = fixture(["difference"], [True])
        with self.assertRaises(AssertionError):
            stats.score_cases(refs, [*pp, pp[0]])

    def test_missing_arm_rejected(self):
        refs, pp = fixture(["difference"], [True])
        with self.assertRaises(AssertionError):
            stats.score_cases(refs, pp[:-1])

    def test_second_attempt_rejected(self):
        refs, pp = fixture(["difference"], [True]); pp[0]["attempt"] = 2
        with self.assertRaises(AssertionError):
            stats.score_cases(refs, pp)

    def test_wilson_zero_not_zero_width(self):
        interval = stats.wilson(0, 30)
        self.assertAlmostEqual(interval["lower"], 0, places=12)
        self.assertAlmostEqual(interval["upper"], .1135133931739688, places=10)

    def test_wilson_one_not_zero_width(self):
        interval = stats.wilson(30, 30)
        self.assertLess(interval["lower"], 1)
        self.assertAlmostEqual(interval["upper"], 1)

    def test_zero_denominator_is_null(self):
        self.assertIsNone(stats.wilson(0, 0)["lower"])

    def test_degenerate_bootstrap_not_fake_certainty(self):
        self.assertIsNone(stats.interval([0]*20, 20)["lower"])
        self.assertEqual(stats.interval([0]*20, 20)["reason"], "degenerate_bootstrap_distribution")

    def test_undefined_draws_disclosed(self):
        r = stats.interval([None, 0, 1], 3)
        self.assertEqual(r["undefined_replicates"], 1)
        self.assertEqual(r["status"], "conditional_on_defined_replicates")

    def test_shared_company_draws_deterministic(self):
        scored = self.score(["difference", "no_difference", "review", "no_difference"], [True, True, False, False], companies=["A", "A", "B", "C"])
        a, b = stats.aggregate(scored, 100, 42), stats.aggregate(scored, 100, 42)
        self.assertEqual(a, b)
        self.assertEqual(a["bootstrap_companies"], 3)
        self.assertEqual(a["paired"][0]["difference"], 0)
        self.assertIsNone(a["paired"][0]["lower"])
        self.assertIsNone(next(p for p in a["paired"] if p["metric"] == "fpr")["difference"])


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.key = {"experiment_id": "N01", "case_id": "case", "arm_id": "N-L", "attempt": 1}

    def test_limits_match_calibration(self):
        self.assertEqual(budget.reservation_check([held()], self.key, 3436, 1)["total_tokens"], 3980)

    def test_overflow_not_truncated(self):
        with self.assertRaisesRegex(budget.BudgetStop, "input_limit"):
            budget.reservation_check([held()], self.key, 3437, 1)

    def test_repeat_case_blocked(self):
        with self.assertRaisesRegex(budget.BudgetStop, "duplicate_case"):
            budget.reservation_check([held(), event(cid="case")], self.key, 100, 1)

    def test_new_unknown_blocks(self):
        with self.assertRaisesRegex(budget.BudgetStop, "unresolved_current_ledger"):
            budget.reservation_check([held(), {**event(), "event_type": "reserved"}], self.key, 100, 1)

    def test_old_reserve_counts_toward_hard_limit(self):
        with patch.dict(CONFIG["budget_policy"], hard_tokens=8459):
            with self.assertRaisesRegex(budget.BudgetStop, "hard_token_limit"):
                budget.reservation_check([held()], self.key, 100, 1)

    def test_sixty_per_arm(self):
        with self.assertRaisesRegex(budget.BudgetStop, "N01_request_limit"):
            budget.reservation_check([held(), *[event(cid=str(i)) for i in range(60)]], self.key, 100, 1)

    def test_formal_no_second_attempt(self):
        with self.assertRaisesRegex(budget.BudgetStop, "attempt_not_authorized"):
            budget.reservation_check([held()], {**self.key, "attempt": 2}, 100, 1)

    def test_no_next_experiment(self):
        with self.assertRaises(budget.BudgetStop):
            budget.reservation_check([held()], {**self.key, "experiment_id": "E01"}, 100, 1)

    def test_n01_token_limit(self):
        with self.assertRaisesRegex(budget.BudgetStop, "N01_token_limit"):
            budget.reservation_check([held(), event(tokens=504000)], self.key, 100, 1)

    def test_adapter_only_authorization_and_budget_changes(self):
        self.assertEqual((Path(__file__).parent / "n01_transport.py").read_text(), adapted()[1])

    def test_transport_settles_and_never_retries(self):
        with tempfile.TemporaryDirectory(dir=LOCAL) as directory:
            root = Path(directory); run = root / "N01/fixture"; run.mkdir(parents=True)
            key = {**self.key, "protocol_version": PROTOCOL, "run_id": "fixture", "issuer_id": "fixture"}
            response = {"model": transport.MODEL, "choices": [{"message": {"content": "{}"}}],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 2, "total_tokens": 102}}
            actual_history = transport.history
            with patch.object(transport, "ONLINE_ROOT", root), patch.object(transport, "verify_frozen"), \
                    patch.object(transport.legacy, "count_prompt", return_value=100), \
                    patch.object(transport.legacy, "_client", return_value=nullcontext(object())), \
                    patch.object(transport.legacy, "_post", return_value=SimpleNamespace(status_code=200, json=lambda: response)) as post, \
                    patch.object(transport, "history", side_effect=lambda: [held(), *actual_history(root)]):
                transport.invoke(run, key, [{"role": "user", "content": "fixture"}], "fixture-key")
                with self.assertRaises(budget.BudgetStop):
                    transport.invoke(run, key, [{"role": "user", "content": "fixture"}], "fixture-key")
                self.assertEqual(post.call_count, 1)
                self.assertEqual(actual_history(root)[0]["event_type"], "settled")


if __name__ == "__main__":
    unittest.main()
