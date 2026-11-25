"""Offline integrity, denominator, tool budget and crash-recovery tests."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import e01_common as common
import e01_budget as budget
import e01_transport as transport
import e01_statistics as stats
import methods
import run_e01
import importlib.util
adapter_spec = importlib.util.spec_from_file_location("e01_build_transport", common.HERE / "build_transport.py")
adapter_module = importlib.util.module_from_spec(adapter_spec)
adapter_spec.loader.exec_module(adapter_module)
adapted = adapter_module.adapted


def hold():
    return next(copy.deepcopy(e) for e in transport.history() if budget.reviewed(e))


def key(arm="E-F1"):
    return {"experiment_id": "E01", "case_id": "fixture-1", "arm_id": arm, "attempt": 1, "run_id": "fixture"}


def settled(step=1, arm="E-A1"):
    return {**key(arm), "step": step, "event_type": "settled", "usage": {"total_tokens": 100}, "contract_violations": []}


class BudgetTests(unittest.TestCase):
    def test_initial_and_three_steps(self):
        h = hold()
        self.assertEqual(budget.reservation_check([h], key(), 100, 1)["total_tokens"], 6884)
        self.assertEqual(budget.reservation_check([h, settled(1), settled(2)], key("E-A1"), 100, 3)["total_tokens"], 3884)

    def test_reject_duplicate_gap_attempt_experiment(self):
        tests = [([hold(), settled(1)], key("E-A1"), 1),
                 ([hold()], key("E-A1"), 3), ([hold()], {**key(), "attempt": 2}, 1),
                 ([hold()], {**key(), "experiment_id": "E08"}, 1)]
        for events, k, step in tests:
            with self.subTest(key=k, step=step), self.assertRaises(transport.BudgetStop):
                budget.reservation_check(events, k, 100, step)

    def test_input_boundaries(self):
        budget.reservation_check([hold()], key(), 6436, 1)
        with self.assertRaisesRegex(transport.BudgetStop, "input_limit"):
            budget.reservation_check([hold()], key(), 6437, 1)
        with self.assertRaisesRegex(transport.BudgetStop, "input_limit"):
            budget.reservation_check([hold()], key("E-A1"), 3437, 1)

    def test_unknown_and_provider_contract_stop(self):
        for e in [{**settled(), "event_type": "usage_unknown", "usage": None},
                  {**settled(), "event_type": "reserved", "usage": None},
                  {**settled(), "contract_violations": ["reasoning_present"]}]:
            with self.subTest(event=e), self.assertRaises(transport.BudgetStop):
                budget.reservation_check([hold(), e], key(), 100, 1)

    def test_preserved_hold_required(self):
        with self.assertRaisesRegex(transport.BudgetStop, "historical_hold"):
            budget.reservation_check([], key(), 100, 1)

    def test_review_and_hard_lines(self):
        for used, expected in [(1200000, "token_review_threshold"), (20000000, "hard_token_limit")]:
            e = {**settled(), "experiment_id": "N01", "usage": {"total_tokens": used}}
            with self.assertRaisesRegex(transport.BudgetStop, expected):
                budget.reservation_check([hold(), e], key(), 100, 1)

    def test_request_limits(self):
        events = [{**settled(arm="E-F1"), "case_id": str(i)} for i in range(120)]
        with self.assertRaisesRegex(transport.BudgetStop, "E01_request_limit"):
            budget.reservation_check([hold(), *events], key(), 100, 1)


class MethodTests(unittest.TestCase):
    def test_adapter_is_exact_documented_diff(self):
        self.assertEqual((common.HERE / "e01_transport.py").read_text(), adapted()[1])

    def test_open_provenance_and_cap(self):
        ids = [f"C{i}" for i in range(12)]
        for requested, shown in [(["C99"], []), (["C0"], ["C0"]), (["C4", "C5"], ids[:4])]:
            with self.subTest(ids=requested), self.assertRaises(ValueError):
                methods.open_ids({"request_ids": requested}, ids, shown, "E-A1")

    def test_numeric_grounding_and_recomputation(self):
        visible = {"documents": [{"id": "C1", "text": "2024 Revenue 10; expense 3"}]}
        answer = {"y": "entailed", "e": ["C1"], "o": [["C1", "USD", ["10", "3"]]], "c": "G1[1]-G1[2]", "r": "7"}
        self.assertEqual(methods.decode_final(answer, ["C1"], visible, "numeric")["label"], "entailed")
        for bad in [{**answer, "r": "8"}, {**answer, "o": [["C1", "USD", ["11", "3"]]]}]:
            with self.assertRaises(ValueError):
                methods.decode_final(bad, ["C1"], visible, "numeric")
        with self.assertRaises(ValueError):
            methods.decode_final(answer, [], visible, "numeric")

    def test_settled_replay_without_network(self):
        with tempfile.TemporaryDirectory(dir=common.HERE) as d:
            run = Path(d)
            response = {"usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}, "choices": []}
            (run / "response.json").write_text(json.dumps(response))
            messages = [{"role": "user", "content": "fixture"}]
            event = {**key(), "run_id": run.name, "step": 1, "event_type": "settled", "status": "completed",
                     "usage": response["usage"], "response_path": "response.json",
                     "input_sha256": common.fingerprint(transport.make_body(messages, "E-F1"))}
            with patch.object(transport, "history", return_value=[event]), patch.object(transport, "invoke") as network:
                actual, cached = run_e01.response_once(run, key(), messages, "fixture", 1, 100)
                self.assertTrue(cached)
                self.assertEqual(actual, response)
                network.assert_not_called()
                event["event_type"] = "usage_unknown"
                with self.assertRaises(transport.ServiceStop):
                    run_e01.response_once(run, key(), messages, "fixture", 1, 100)
                network.assert_not_called()


class ScoringTests(unittest.TestCase):
    def fixture(self):
        refs, pp = [], []
        for i, s in enumerate(("ie_false", "ie_true", "numeric_false", "numeric_true")):
            label = "entailed" if s.endswith("true") else "refuted"
            refs.append({"case_id": str(i), "issuer_id": str(i), "stratum": s, "label": label, "relevant_context": [1]})
            for arm in stats.ARMS:
                pp.append({"protocol_version": "fixture", "run_id": "fixture", "experiment_id": "E01", "case_id": str(i),
                           "issuer_id": str(i), "arm_id": arm, "attempt": 1, "batch": 1, "status": "completed", "error_code": None,
                           "result": {"label": label, "evidence_ids": ["C1"]}, "tokens": 100, "model_calls": 1,
                           "elapsed_ms": 1, "unknown_reserved_tokens": 0})
        return refs, pp

    def test_failure_review_kept_in_denominator(self):
        refs, pp = self.fixture()
        pp[0].update(status="invalid_output", result=None)
        pp[2]["result"]["label"] = "review"
        g = stats.totals([r for r in stats.score_cases(refs, pp) if r["arm_id"] == "E-F1"])
        self.assertEqual((g["correct"], g["n_planned"], g["claim_accuracy"], g["n_unresolved"]), (2, 4, .5, 2))

    def test_no_missing_duplicate_or_extra_conditions(self):
        refs, pp = self.fixture()
        for p in [pp[:-1], pp+[pp[0]], pp[:-1]+[pp[0]]]:
            with self.assertRaises(AssertionError):
                stats.score_cases(refs, p)

    def test_paired_stratified_deterministic_and_degenerate(self):
        refs, pp = self.fixture()
        rr = stats.score_cases(refs, pp)
        a, b = stats.aggregate(rr, 20), stats.aggregate(rr, 20)
        self.assertEqual(a, b)
        self.assertEqual(a["strata_quotas"], {r["stratum"]: 1 for r in refs})
        self.assertEqual(a["paired"][0]["difference"], 0)
        self.assertIsNone(a["paired"][0]["lower"])
        self.assertEqual(a["paired"][0]["reason"], "degenerate_bootstrap_distribution")


if __name__ == "__main__":
    unittest.main(verbosity=2)
