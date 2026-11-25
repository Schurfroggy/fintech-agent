"""Offline scoring fixtures; no documents, model services or production imports."""

import copy
from decimal import Decimal
import json
import unittest

from r00_scoring_v2 import aggregate_cases, paired_bootstrap, score_case, score_predictions


def reference(**changes):
    value = {"case_id": "case-1", "issuer_id": "issuer-1",
             "statement": "balance_sheet", "concept": "total_assets",
             "period": "2023-12-31", "scope": "consolidated", "currency": "CNY",
             "unit": "currency", "value_base": "10000"}
    value.update(changes)
    return value


def output(**changes):
    value = {"statement": "balance_sheet", "concept": "total_assets",
             "period": "2023-12-31", "scope": "consolidated", "currency": "CNY",
             "unit": "currency", "value": "10000", "source_id": "native#1"}
    value.update(changes)
    return value


class StrictScoringTests(unittest.TestCase):
    def assertCounts(self, scored, c, o, g):
        self.assertEqual((scored["C"], scored["O"], scored["G"]), (c, o, g))

    def test_exact_value_and_unit_conversion(self):
        result = score_case([reference()], [output(value="1.0000", unit="万元")])
        self.assertCounts(result, 1, 1, 1)
        self.assertEqual(result["precision"], 1)

    def test_reader_base_value_does_not_apply_scale_twice(self):
        result = score_case([reference()], [output(scale=10000)])
        self.assertCounts(result, 1, 1, 1)

    def test_precision_does_not_erase_wrong_period_candidate(self):
        result = score_case([reference()], [output(period="2022-12-31"), output()])
        self.assertCounts(result, 1, 2, 1)
        self.assertEqual(result["precision"], 0.5)
        self.assertIn("period", result["output_scores"][0]["reason_codes"])

    def test_only_wrong_period_remains_in_output_denominator(self):
        result = score_case([reference()], [output(period="2024-12-31")])
        self.assertCounts(result, 0, 1, 1)
        self.assertEqual(result["recall"], 0)

    def test_duplicates_count_even_when_identical(self):
        result = score_case([reference()], [output(), output()])
        self.assertCounts(result, 1, 2, 1)
        self.assertEqual(result["output_scores"][1]["reason_codes"], ["duplicate_correct_output"])

    def test_conflicting_duplicate_each_counts(self):
        result = score_case([reference()], [output(value="9999"), output(), output(value="10001")])
        self.assertCounts(result, 1, 3, 1)

    def test_invalid_nonempty_values_count_in_precision_denominator(self):
        for value in ("not-a-number", "-", True, "NaN", "Infinity", {}, [], float("nan")):
            with self.subTest(value=value):
                result = score_case([reference()], [output(value=value)])
                self.assertCounts(result, 0, 1, 1)
                self.assertIn("invalid_value", result["output_scores"][0]["reason_codes"])
                json.dumps(result, allow_nan=False)

    def test_zero_is_an_answer_and_missing_is_not(self):
        result = score_case([reference(value_base="0")], [output(value=0)])
        self.assertCounts(result, 1, 1, 1)
        for value in (None, "", "   "):
            result = score_case([reference(value_base="0")], [output(value=value)])
            self.assertCounts(result, 0, 0, 1)
            self.assertIsNone(result["precision"])

    def test_whole_failure_keeps_all_gold_denominators(self):
        gold = [reference(), reference(concept="total_equity", value_base="4000")]
        for status in ("timeout", "failed", "invalid_output", "not_run", "budget_blocked"):
            result = score_case(gold, [], status=status)
            self.assertCounts(result, 0, 0, 2)
            self.assertEqual(result["recall"], 0)
            self.assertIsNone(result["precision"])

    def test_partial_output_scores_but_failed_residue_does_not_earn_correct(self):
        self.assertCounts(score_case([reference()], [output()], status="partial"), 1, 1, 1)
        self.assertCounts(score_case([reference()], [output()], status="failed"), 0, 1, 1)

    def test_metadata_errors_do_not_filter_the_output(self):
        for key, value in (("scope", "parent"), ("currency", "USD"), ("unit", "shares"),
                           ("statement", "income_statement")):
            # Wrong statement is an error within the target only when the
            # intended target slot was explicitly supplied before scoring.
            extra = {"target_slot": "balance_sheet/total_assets"} if key == "statement" else {}
            result = score_case([reference()], [output(**{key: value}, **extra)])
            self.assertCounts(result, 0, 1, 1)
            self.assertIn(key, result["output_scores"][0]["reason_codes"])

    def test_non_target_fields_are_retained_as_outside_scope(self):
        result = score_case([reference()], [output(), output(concept="not_a_common_concept")])
        self.assertCounts(result, 1, 1, 1)
        self.assertEqual(result["n_outside_scope"], 1)
        self.assertEqual(len(result["output_scores"]), 2)

    def test_not_applicable_references_excluded_before_scoring(self):
        gold = [reference(), reference(concept="not_applicable", applicable=False, value_base=None)]
        result = score_case(gold, [output(), output(concept="not_applicable")])
        self.assertCounts(result, 1, 1, 1)
        self.assertEqual(result["output_scores"][1]["reason_codes"], ["reference_not_applicable"])

    def test_empty_reference_has_null_rates(self):
        result = score_case([], [])
        self.assertCounts(result, 0, 0, 0)
        self.assertIsNone(result["precision"])
        self.assertIsNone(result["recall"])

    def test_strict_decimal_arithmetic_has_no_rounding_tolerance(self):
        huge = "1234567890123456789012345678901234567890.000000000001"
        self.assertCounts(score_case([reference(value_base=huge)], [output(value=Decimal(huge))]), 1, 1, 1)
        self.assertCounts(score_case([reference(value_base="0.1234567890123456789")],
                                    [output(value="0.1234567890123456790")]), 0, 1, 1)

    def test_exact_duration_start_is_required(self):
        gold = reference(statement="income_statement", concept="revenue", period="2023-01-01/2023-12-31")
        pred = output(statement="income_statement", concept="revenue", period="2023-04-01/2023-12-31")
        self.assertCounts(score_case([gold], [pred]), 0, 1, 1)

    def test_inputs_not_mutated_and_decimal_records_serializable(self):
        gold, pred = [reference(value_base=Decimal("10000"))], [output(value=Decimal("10000"))]
        before = copy.deepcopy((gold, pred))
        result = score_case(gold, pred)
        self.assertEqual((gold, pred), before)
        json.dumps(result, allow_nan=False)

    def test_bad_reference_and_duplicates_fail_closed(self):
        for gold in ([reference(), reference()], [reference(value_base="NaN")], [reference(period=None)]):
            with self.assertRaises(ValueError):
                score_case(gold, [output()])

    def test_prediction_wrapper_retains_first_attempt_only(self):
        pred = {"case_id": "case-1", "issuer_id": "issuer-1", "arm_id": "R-P", "status": "completed",
                "result": [output()], "attempt": 1, "run_id": "fixture"}
        scored = score_predictions([reference()], [pred])
        self.assertEqual(scored[0]["run_id"], "fixture")
        with self.assertRaises(ValueError):
            score_predictions([reference()], [pred, pred])
        with self.assertRaises(ValueError):
            score_predictions([reference()], [{**pred, "attempt": 2}])

    def test_missing_planned_prediction_cannot_remove_reference_denominator(self):
        pred = {"case_id": "case-1", "issuer_id": "issuer-1", "arm_id": "R-P",
                "status": "completed", "result": [output()]}
        gold = [reference(), reference(case_id="case-2", issuer_id="issuer-2")]
        with self.assertRaises(ValueError):
            score_predictions(gold, [pred])
        with self.assertRaises(ValueError):
            score_predictions([reference()], [pred], expected_arms=("R-U", "R-V", "R-P"))


    def test_cash_flow_net_income_is_legitimate_outside_frozen_scope(self):
        gold = [reference(statement="income_statement", concept="net_income")]
        rows = [output(statement="income_statement", concept="net_income"),
                output(statement="cash_flow_statement", concept="net_income")]
        result = score_case(gold, rows)
        self.assertCounts(result, 1, 1, 1)
        self.assertEqual(result["output_scores"][1]["reason_codes"], ["outside_target_scope"])
        self.assertIsNone(result["output_scores"][1]["target_id"])
        self.assertEqual(result["n_outside_scope"], 1)

    def test_same_concept_in_two_statements_keeps_distinct_slots(self):
        gold = [reference(statement=statement, concept="net_income")
                for statement in ("income_statement", "cash_flow_statement")]
        rows = [output(statement=statement, concept="net_income")
                for statement in ("income_statement", "cash_flow_statement")]
        result = score_case(gold, rows)
        self.assertCounts(result, 2, 2, 2)
        self.assertEqual({r["target_id"] for r in result["output_scores"]},
                         {"income_statement/net_income", "cash_flow_statement/net_income"})

    def test_no_implicit_rerouting_with_unique_or_multiple_same_concepts(self):
        for statements in (("income_statement",), ("income_statement", "cash_flow_statement")):
            gold = [reference(statement=s, concept="net_income") for s in statements]
            result = score_case(gold, [output(statement="balance_sheet", concept="net_income")])
            self.assertCounts(result, 0, 0, len(statements))
            self.assertEqual(result["output_scores"][0]["reason_codes"], ["outside_target_scope"])
            self.assertEqual(result["n_outside_scope"], 1)

    def test_explicit_intent_keeps_wrong_statement_in_precision_denominator(self):
        gold = [reference(statement="income_statement", concept="net_income")]
        row = output(statement="cash_flow_statement", concept="net_income",
                     target_slot="income_statement/net_income")
        result = score_case(gold, [row])
        self.assertCounts(result, 0, 1, 1)
        self.assertEqual(result["output_scores"][0]["reason_codes"], ["statement"])

    def test_outside_slot_exclusion_does_not_erase_wrong_period_inside_slot(self):
        gold = [reference(statement="income_statement", concept="net_income")]
        rows = [output(statement="income_statement", concept="net_income"),
                output(statement="income_statement", concept="net_income", period="2022-12-31"),
                output(statement="cash_flow_statement", concept="net_income")]
        result = score_case(gold, rows)
        self.assertCounts(result, 1, 2, 1)
        self.assertIn("period", result["output_scores"][1]["reason_codes"])
        self.assertFalse(result["output_scores"][2]["in_scope"])


class AggregationTests(unittest.TestCase):
    def fixtures(self):
        rows = []
        for cid, issuer in (("case-1", "issuer-1"), ("case-2", "issuer-2")):
            for arm in ("R-U", "R-V", "R-P"):
                gold = [reference(case_id=cid, issuer_id=issuer)]
                pred = [] if arm == "R-U" and cid == "case-2" else [output()]
                rows.append(score_case(gold, pred, arm_id=arm, status="failed" if not pred else "completed"))
        return rows

    def test_micro_counts_keep_failed_case(self):
        result = aggregate_cases(self.fixtures())
        upstream = next(r for r in result["overall"] if r["arm_id"] == "R-U")
        self.assertEqual((upstream["C"], upstream["O"], upstream["G"]), (1, 1, 2))
        self.assertEqual(upstream["precision"], 1)
        self.assertEqual(upstream["recall"], 0.5)
        self.assertEqual(upstream["status_counts"], {"completed": 1, "failed": 1})
        self.assertEqual(len(result["by_company"]), 6)

    def test_statement_totals_do_not_mix_reports(self):
        rows = self.fixtures()
        result = aggregate_cases(rows)
        for overall in result["overall"]:
            groups = [r for r in result["by_statement"] if r["arm_id"] == overall["arm_id"]]
            for key in ("C", "O", "G"):
                self.assertEqual(sum(r[key] for r in groups), overall[key])

    def test_paired_bootstrap_is_reproducible_and_counts_undefined_precision(self):
        a = paired_bootstrap(self.fixtures(), "R-P", "R-U", replicates=80, seed=42)
        b = paired_bootstrap(self.fixtures(), "R-P", "R-U", replicates=80, seed=42)
        self.assertEqual(a, b)
        precision, recall = a
        self.assertGreater(precision["undefined_replicates"], 0)
        self.assertEqual(recall["undefined_replicates"], 0)
        self.assertEqual(recall["delta"], 0.5)

    def test_paired_bootstrap_requires_both_arms_in_every_case(self):
        rows = [r for r in self.fixtures() if not (r["case_id"] == "case-2" and r["arm_id"] == "R-U")]
        with self.assertRaises(ValueError):
            paired_bootstrap(rows, "R-P", "R-U", replicates=10)

    def test_aggregation_rejects_duplicate_case_results(self):
        rows = self.fixtures()
        with self.assertRaises(ValueError):
            aggregate_cases(rows + rows[:1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
