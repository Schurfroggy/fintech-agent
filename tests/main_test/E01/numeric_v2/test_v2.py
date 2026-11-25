import copy
from fractions import Fraction
import unittest
import contract_v2 as c
import metrics_v2 as m


def sample():
    visible = {"claim": "The change is 33.33%.", "documents": [{"id": "C1", "text": "Amounts USD: 1, 3, ( 0.77 | ), ( 1.51 | )"}]}
    obj = {"y": "entailed", "e": ["C1"], "o": {"a": ["C1", "USD", "1"], "b": ["C1", "USD", "3"]},
           "c": [["a/b*100", "33.33", 2, "percent"]]}
    return visible, obj


class NegativeTests(unittest.TestCase):
    def test_split_cells(self):
        for text, number in [("( 0.77 | )", "-0.77"), ("($1,234 | )", "-1234"), ("( 820,882 | )", "-820882"), ("( $ 1.51 | )", "-1.51")]:
            with self.subTest(text=text):
                values = c.source_numbers(text)
                self.assertEqual(values[c.v1.amount(number)], 1)
                self.assertNotIn(-c.v1.amount(number), values)

    def test_ordinary_signs_unchanged(self):
        text = "1,000 ( 2.5 ) -3.5 −4.5 +5.5"
        self.assertEqual(c.source_numbers(text), c.v1.source_numbers(text))

    def test_never_merge_rows_or_multiple_amount_cells(self):
        for text in ["( 12\n | )", "( 12 | 34 )", "( 12 | | )"]:
            self.assertNotIn(Fraction(-12), c.source_numbers(text))
        self.assertEqual(c.source_numbers("| ( 12 | ) | 34 |"), {Fraction(-12): 1, Fraction(34): 1})

    def test_bad_positive_sign_not_accepted(self):
        v, o = sample()
        o["o"] = {"loss": ["C1", "USD", "0.77"]}
        o["c"] = [["loss", "0.77", None, "USD"]]
        self.assertFalse(c.assess(o, ["C1"], v, "numeric")["source_valid"])
        o["o"]["loss"][2] = "-0.77"
        o["c"][0][1] = "-0.77"
        self.assertTrue(c.assess(o, ["C1"], v, "numeric")["contract_valid"])


class ProtocolTests(unittest.TestCase):
    def test_rounding_declared_and_exact(self):
        v, o = sample()
        self.assertTrue(c.assess(o, ["C1"], v, "numeric")["contract_valid"])
        o["c"][0][2] = None
        self.assertFalse(c.assess(o, ["C1"], v, "numeric")["calculation_valid"])

    def test_wrong_arithmetic_still_rejected_label_retained(self):
        v, o = sample()
        o["c"][0][1] = "33.34"
        a = c.assess(o, ["C1"], v, "numeric")
        self.assertEqual(a["label"], "entailed")
        self.assertTrue(a["source_valid"])
        self.assertFalse(a["calculation_valid"])

    def test_multiple_calculations(self):
        v, o = sample()
        o["c"].append(["b/a", "3", None, "ratio"])
        a = c.assess(o, ["C1"], v, "numeric")
        self.assertTrue(a["contract_valid"])
        self.assertEqual(len(a["calculation_checks"]), 2)

    def test_abs_and_negative_direction(self):
        v, o = sample()
        o["o"] = {"current": ["C1", "USD", "-0.77"], "prior": ["C1", "USD", "-1.51"]}
        o["c"] = [["(abs(prior)-abs(current))/abs(prior)*100", "49.01", 2, "percent"]]
        self.assertTrue(c.assess(o, ["C1"], v, "numeric")["contract_valid"])
        o["c"][0][0] = "(abs(current)-abs(prior))/abs(prior)*100"
        self.assertFalse(c.assess(o, ["C1"], v, "numeric")["calculation_valid"])

    def test_unused_and_unknown_variables(self):
        v, o = sample()
        for expr in ["a", "unknown-a", "G1[0]", "a/0"]:
            q = copy.deepcopy(o)
            q["c"][0][0] = expr
            self.assertFalse(c.assess(q, ["C1"], v, "numeric")["calculation_valid"])

    def test_unopened_and_missing_source(self):
        v, o = sample()
        self.assertFalse(c.assess(o, [], v, "numeric")["source_valid"])
        o["o"]["b"][2] = "4"
        self.assertFalse(c.assess(o, ["C1"], v, "numeric")["source_valid"])

    def test_hypothesis_requires_explicit_condition(self):
        v, o = sample()
        v["claim"] = "If value falls to 2, the decrease from 3 is 33.33%."
        o["o"]["a"] = ["HYP", "USD", "2", "If value falls to 2"]
        o["c"] = [["(b-a)/b*100", "33.33", 2, "percent"]]
        self.assertTrue(c.assess(o, ["C1"], v, "numeric")["contract_valid"])
        o["o"]["a"] = ["HYP", "USD", "33.33", v["claim"]]
        self.assertFalse(c.assess(o, ["C1"], v, "numeric")["source_valid"])

    def test_hypothesis_not_filing_replacement(self):
        v, o = sample()
        v["claim"] = "If value is 3, the ratio is 1."
        o["o"] = {"a": ["HYP", "USD", "3", "If value is 3"]}
        o["c"] = [["a/a", "1", None, "ratio"]]
        self.assertFalse(c.assess(o, ["C1"], v, "numeric")["source_valid"])

    def test_precision_no_hidden_tolerance(self):
        v, o = sample()
        for dp in [-1, 9, True, "2"]:
            q = copy.deepcopy(o)
            q["c"][0][2] = dp
            self.assertFalse(c.assess(q, ["C1"], v, "numeric")["schema_valid"])
        self.assertEqual(c.compute("a/b", {"a": Fraction(1), "b": Fraction(8)})[0], Fraction(1, 8))
        self.assertEqual(round(Fraction(125, 1000), 2), Fraction(12, 100))

    def test_no_python_execution(self):
        for expr in ["__import__('os').system('true')", "a.__class__", "2**999999", "[x for x in a]", "open('secret')", "sum([a,b])"]:
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                c.compute(expr, {"a": Fraction(1), "b": Fraction(2)})

    def test_review_and_ie(self):
        v, o = sample()
        r = {"y": "review", "e": [], "o": {}, "c": []}
        a = c.assess(r, [], v, "numeric")
        self.assertTrue(a["schema_valid"])
        self.assertFalse(a["contract_valid"])
        a = c.assess({"y": "entailed", "e": ["C1"], "o": [], "c": None}, ["C1"], v, "ie")
        self.assertTrue(a["contract_valid"])
        self.assertIsNone(a["calculation_valid"])

    def test_duplicate_keys_and_schema_failure(self):
        v, o = sample()
        self.assertIsNone(c.assess('{"y":"entailed","y":"refuted"}', [], v, "numeric")["label"])
        self.assertIsNone(c.assess('{"y":"entailed"', [], v, "numeric")["label"])
        self.assertEqual(c.assess('{"y":"entailed"}', [], v, "numeric")["label"], "entailed")


class MetricTests(unittest.TestCase):
    def test_independent_label_and_joint(self):
        v, o = sample()
        o["c"][0][1] = "99"
        a = c.assess(o, ["C1"], v, "numeric")
        score = m.score({"case_id": "fixture", "arm_id": "E-F1", "assessment": a, "tokens": 10, "model_calls": 1, "status": "returned"}, {"label": "entailed", "kind": "numeric"})
        self.assertEqual((score["label_accuracy"], score["calculation_pass_rate"], score["joint_success_rate"]), (1, 0, 0))

    def test_missing_and_review_kept_in_denominator(self):
        rr = []
        for i, a in enumerate([None, {"label": "review"}]):
            rr.append(m.score({"case_id": str(i), "arm_id": "E-F1", "assessment": a, "tokens": 0, "model_calls": 0, "status": "not_run"}, {"label": "entailed", "kind": "numeric"}))
        row = next(x for x in m.aggregate(rr) if x["arm_id"] == "E-F1" and x["kind"] == "all" and x["metric"] == "label_accuracy")
        self.assertEqual((row["numerator"], row["denominator"]), (0, 2))


if __name__ == "__main__":
    unittest.main(verbosity=2)
