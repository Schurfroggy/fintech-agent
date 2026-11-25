"""Offline failure-path and scientific-contract checks; never contact a service."""
import json
import unittest
from unittest.mock import patch
from contextlib import nullcontext
from pathlib import Path
import tempfile
from types import SimpleNamespace

import methods
import transport as t
from online_common import CONFIG
from online_common import LOCAL, PROTOCOL


def event(case="other", arm="N-L", used=20, status="settled"):
    return {"experiment_id": "ONLINE-CAL", "case_id": case, "arm_id": arm,
            "event_type": status, "usage": {"total_tokens": used}, "contract_violations": []}


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.key = {"experiment_id": "ONLINE-CAL", "case_id": "case", "arm_id": "N-L"}

    def rejected(self, code, events=None, count=100, step=1, key=None):
        with self.assertRaises(t.BudgetStop) as ctx:
            t.reservation_check(events or [], key or self.key, count, step)
        self.assertEqual(ctx.exception.code, code)

    def test_full_envelope_reserved(self):
        self.assertEqual(t.reservation_check([], self.key, 100, 1)["total_tokens"], 3980)

    def test_hosted_headroom_fits_exactly(self):
        self.assertEqual(t.reservation_check([], self.key, 3436, 1)["prompt_tokens"], 3500)

    def test_input_overflow(self):
        self.rejected("input_limit", count=3437)

    def test_no_second_n_call(self):
        self.rejected("step_limit", step=2)

    def test_no_fourth_e_call(self):
        self.rejected("step_limit", step=4, key={**self.key, "arm_id": "E-A1"})

    def test_unclosed_reservation_blocks(self):
        self.rejected("unresolved_current_ledger", [event(status="reserved")])

    def test_unknown_charge_blocks(self):
        self.rejected("unresolved_current_ledger", [event(status="usage_unknown")])

    def test_contract_violation_blocks(self):
        self.rejected("provider_contract_review", [{**event(), "contract_violations": ["reasoning_present"]}])

    def test_duplicate_step_blocks(self):
        self.rejected("duplicate_step_or_case", [event(case="case")])

    def test_skip_step_blocks(self):
        self.rejected("duplicate_step_or_case", step=2, key={**self.key, "arm_id": "E-A1"})

    def test_arm_calibration_cap(self):
        self.rejected("calibration_request_limit", [event(case="a"), event(case="b")])

    def test_twelve_call_cap(self):
        self.rejected("calibration_request_limit", [event(case=str(i), arm="E-A1") for i in range(12)])

    def test_calibration_token_cap(self):
        self.rejected("calibration_token_limit", [event(arm="N-H", used=53000)])

    def test_formal_experiment_not_authorized(self):
        self.rejected("experiment_not_authorized", key={**self.key, "experiment_id": "N01"})

    def test_review_threshold(self):
        with patch.dict(CONFIG["budget_policy"], review_tokens=3990):
            self.rejected("token_review_threshold", [event(arm="N-H", used=20)])

    def test_hard_threshold(self):
        with patch.dict(CONFIG["budget_policy"], hard_tokens=3990):
            self.rejected("hard_token_limit", [event(arm="N-H", used=20)])

    def test_body_matches_plan(self):
        body = t.make_body([{"role": "user", "content": "fixture"}], "E-F1")
        self.assertEqual(body["max_tokens"], 384)
        self.assertFalse(body["enable_thinking"])
        self.assertEqual(body["temperature"], 0.2)
        self.assertEqual(body["top_p"], 0.95)
        self.assertEqual(t.LIMITS["E-F1"][0], 6500)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.ids = [f"C{i}" for i in range(12)]

    def test_adaptive_can_open_rank_twelve(self):
        self.assertEqual(methods.open_ids('{"request_ids":["C11"]}', self.ids, [], "E-A1"), ["C11"])

    def test_restricted_cannot_open_rank_six(self):
        with self.assertRaises(ValueError):
            methods.open_ids('{"request_ids":["C5"]}', self.ids, [], "E-F3")

    def test_restricted_can_open_rank_five(self):
        self.assertEqual(methods.open_ids('{"request_ids":["C4"]}', self.ids, [], "E-F3"), ["C4"])

    def test_cumulative_five(self):
        with self.assertRaises(ValueError):
            methods.open_ids('{"request_ids":["C3","C4","C5"]}', self.ids, self.ids[:3], "E-A1")
        self.assertEqual(len(methods.open_ids('{"request_ids":["C3","C4"]}', self.ids, self.ids[:3], "E-A1")), 2)

    def test_cannot_reopen(self):
        with self.assertRaises(ValueError):
            methods.open_ids('{"request_ids":["C0"]}', self.ids, ["C0"], "E-A1")

    def test_final_requires_verdict(self):
        with self.assertRaises(ValueError):
            methods.decode_final('{"request_ids":["C0"]}', ["C0"], {}, "ie")

    def test_unread_citation_invalid(self):
        with self.assertRaises(ValueError):
            methods.decode_final('{"y":"entailed","e":["C1"],"o":[],"c":null}', ["C0"], {}, "ie")

    def test_empty_nonreview_citation_invalid(self):
        with self.assertRaises(ValueError):
            methods.decode_final('{"y":"entailed","e":[],"o":[],"c":null}', ["C0"], {}, "ie")

    def test_explicit_abstention_retained(self):
        result = methods.decode_final('{"y":"review","e":[],"o":[],"c":null}', ["C0"], {}, "ie")
        self.assertEqual(result["label"], "review")

    def test_numeric_recompute(self):
        v = {"documents": [{"id": "C0", "text": "Revenue 10; costs 4"}]}
        raw = {"y": "entailed", "e": ["C0"], "o": [["C0", "USD", ["10", "4"]]], "c": "G1[1]-G1[2]", "r": "6"}
        self.assertEqual(methods.decode_final(json.dumps(raw), ["C0"], v, "numeric")["label"], "entailed")
        raw["r"] = "7"
        with self.assertRaises(ValueError):
            methods.decode_final(json.dumps(raw), ["C0"], v, "numeric")

    def test_numeric_operand_must_be_in_source(self):
        v = {"documents": [{"id": "C0", "text": "Revenue 10; costs 4"}]}
        raw = {"y": "entailed", "e": ["C0"], "o": [["C0", "USD", ["11"]]], "c": "G1[1]", "r": "11"}
        with self.assertRaises(ValueError):
            methods.decode_final(json.dumps(raw), ["C0"], v, "numeric")

    def test_non_executable_numeric_contract(self):
        with self.assertRaises(ValueError):
            methods.numeric_contract.compute('__import__("os").system("id")', [])


class TransportIntegrationTests(unittest.TestCase):
    def scenario(self, failed):
        with tempfile.TemporaryDirectory(dir=LOCAL) as directory:
            root = Path(directory)
            run = root / "ONLINE-CAL/fixture"
            run.mkdir(parents=True)
            key = {"protocol_version": PROTOCOL, "run_id": "fixture", "experiment_id": "ONLINE-CAL",
                   "case_id": "fixture-case", "issuer_id": "fixture", "arm_id": "N-L", "attempt": 1}
            response = {"code": 30001, "message": "insufficient balance"} if failed else {
                "model": t.MODEL, "choices": [{"message": {"content": "{}"}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 2, "total_tokens": 102}}
            fake = SimpleNamespace(status_code=402 if failed else 200, json=lambda: response)
            with patch.object(t, "ONLINE_ROOT", root), patch.object(t, "verify_frozen"), \
                    patch.object(t.legacy, "count_prompt", return_value=100), \
                    patch.object(t.legacy, "_client", return_value=nullcontext(object())), \
                    patch.object(t.legacy, "_post", return_value=fake) as post:
                if failed:
                    with self.assertRaises(t.ServiceStop):
                        t.invoke(run, key, [{"role": "user", "content": "fixture"}], "fixture-key")
                else:
                    t.invoke(run, key, [{"role": "user", "content": "fixture"}], "fixture-key")
                records = t.history()
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["event_type"], "usage_unknown" if failed else "settled")
                self.assertEqual(records[0]["reservation"]["total_tokens"], 3980)
                with self.assertRaises(t.BudgetStop):
                    t.invoke(run, key, [{"role": "user", "content": "fixture"}], "fixture-key")
                self.assertEqual(post.call_count, 1)
                self.assertNotIn("fixture-key", (run / "requests.jsonl").read_text())
                self.assertNotIn("fixture-key", (run / records[0]["request_path"]).read_text())

    def test_settlement_and_no_repeat(self):
        self.scenario(False)

    def test_http402_keeps_reservation_no_retry(self):
        self.scenario(True)


if __name__ == "__main__":
    unittest.main()
