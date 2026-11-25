"""Synthetic, offline checks for the independent validator's count arithmetic."""
import unittest

from validate_r01 import independent_counts


class IndependentCountsTests(unittest.TestCase):
    def setUp(self):
        self.reference = {
            "statement": "income_statement", "concept": "net_income",
            "value_base": "1000", "period": "2023", "scope": "consolidated",
            "currency": "CNY", "unit": "currency",
        }
        self.output = {
            "statement": "income_statement", "concept": "net_income",
            "value": "1", "period": "2023", "scope": "consolidated",
            "currency": "CNY", "unit": "千元",
        }

    def counts(self, outputs, expected, status="completed", reference=None):
        result = independent_counts([reference or self.reference], outputs, status)
        self.assertEqual(tuple(result[k] for k in ("C", "O", "G")), expected)
        return result

    def test_unit_normalization_is_exact(self):
        self.counts([self.output], (1, 1, 1))

    def test_duplicate_correct_outputs_count_once_in_c(self):
        result = self.counts([self.output, self.output], (1, 2, 1))
        self.assertEqual([r["C"] for r in result["output_counts"]], [1, 0])

    def test_failure_residual_keeps_o_without_c(self):
        self.counts([self.output], (0, 1, 1), status="failed")

    def test_timeout_residual_keeps_o_without_c(self):
        self.counts([self.output], (0, 1, 1), status="timeout")

    def test_cross_statement_same_concept_is_outside_scope(self):
        self.counts([{**self.output, "statement": "cash_flow_statement"}], (0, 0, 1))

    def test_wrong_period_still_counts_in_o(self):
        self.counts([{**self.output, "period": "2022"}], (0, 1, 1))

    def test_nonfinite_is_attempted_but_invalid(self):
        self.counts([{**self.output, "value": "NaN"}], (0, 1, 1))

    def test_boolean_is_attempted_but_not_numeric(self):
        self.counts([{**self.output, "value": True}], (0, 1, 1))

    def test_blank_does_not_count_in_o(self):
        self.counts([{**self.output, "value": " "}], (0, 0, 1))

    def test_nonpresent_value_does_not_earn_c(self):
        self.counts([{**self.output, "value_status": "missing"}], (0, 1, 1))

    def test_zero_is_an_answer(self):
        self.counts([{**self.output, "value": "0"}], (1, 1, 1),
                    reference={**self.reference, "value_base": "0"})

    def test_large_exact_amount_avoids_decimal_context_rounding(self):
        self.counts([{**self.output, "value": "123456789012345678901234567890.123"}], (1, 1, 1),
                    reference={**self.reference, "value_base": "123456789012345678901234567890123"})


if __name__ == "__main__":
    unittest.main()
