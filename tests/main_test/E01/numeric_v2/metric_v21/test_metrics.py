from pathlib import Path
import sys
import unittest
import copy
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import contract_v2 as old
import contract_v2_1 as new
import metrics_v2_1 as metrics


class SplitTests(unittest.TestCase):
    def test_unused_correct_expression_not_wrong_arithmetic(self):
        v = {"claim": "Value is 1.", "documents": [{"id": "C1", "text": "1 and 3"}]}
        o = {"y": "entailed", "e": ["C1"], "o": {"a": ["C1", "USD", "1"], "b": ["C1", "USD", "3"]}, "c": [["a", "1", None, "USD"]]}
        a, b = old.assess(o, ["C1"], v, "numeric"), new.assess(o, ["C1"], v, "numeric")
        self.assertFalse(a["calculation_valid"])
        self.assertTrue(b["calculation_valid"])
        self.assertFalse(b["operand_usage_valid"])
        self.assertFalse(a["contract_valid"] or b["contract_valid"])
        self.assertEqual(a["label"], b["label"])

    def test_joint_and_label_unchanged_across_error_matrix(self):
        v = {"claim": "Value is 4.", "documents": [{"id": "C1", "text": "1 and 3"}]}
        for expr, reported in [("a+b", "4"), ("a+b", "5"), ("a", "1"), ("a", "2"), ("unknown", "1")]:
            for shown in ([], ["C1"]):
                with self.subTest(expr=expr, reported=reported, shown=shown):
                    o = {"y": "entailed", "e": ["C1"], "o": {"a": ["C1", "USD", "1"], "b": ["C1", "USD", "3"]}, "c": [[expr, reported, None, "USD"]]}
                    a, b = old.assess(o, shown, v, "numeric"), new.assess(o, shown, v, "numeric")
                    self.assertEqual(a["label"], b["label"])
                    self.assertEqual(a["source_valid"], b["source_valid"])
                    self.assertEqual(a["contract_valid"], b["contract_valid"])

    def test_new_metric_keeps_numeric_denominator(self):
        refs = {"kind": "numeric", "label": "entailed"}
        p = {"case_id": "x", "arm_id": "E-F1", "status": "returned", "tokens": 0, "model_calls": 0,
             "assessment": {"label": "entailed", "calculation_valid": True, "operand_usage_valid": False, "contract_valid": False}}
        row = metrics.score(p, refs)
        self.assertEqual((row["label_accuracy"], row["calculation_pass_rate"], row["operand_usage_compliance_rate"], row["joint_success_rate"]), (1, 1, 0, 0))
        p["assessment"] = None
        rows = metrics.aggregate([row, metrics.score(p, refs)])
        self.assertEqual(next(r for r in rows if r["arm_id"] == "E-F1" and r["kind"] == "all" and r["metric"] == "calculation_pass_rate")["value"], .5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
