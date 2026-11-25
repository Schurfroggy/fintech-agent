"""Synthetic scorer checks; no experimental predictions or held-out data are opened."""

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LOCAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LOCAL / "src"))
from score_r00 import compare


def target(value="0"):
    return {"statement": "balance_sheet", "concept": "total_assets", "period": "2023-12-31",
            "period_start": None, "period_end": "2023-12-31", "currency": "CNY",
            "scope": "consolidated", "unit": "currency", "value_base": value}


def field(value, **edit):
    result = {k: v for k, v in target().items() if k not in {"value_base", "period_start", "period_end"}}
    result.update(value=value, source_id="fixture", **edit)
    return result


def jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


class TestScoreR00(unittest.TestCase):
    def test_exact_decimal_and_zero(self):
        self.assertEqual(compare(target(), [field("0")])[:3], (1, 1, ["correct"]))
        self.assertEqual(compare(target(), [field(None)])[:3], (0, 0, ["missing"]))
        self.assertEqual(compare(target("12345678901234567890123456789.123456789"),
            [field("12345678901234567890123456789.123456788")])[:3], (0, 1, ["amount"]))
        self.assertEqual(compare(target("10001"), [field("1.0001", unit="万元")])[:2], (1, 1))
        self.assertEqual(compare(target("10000"), [field("1")])[:3], (0, 1, ["scale"]))

    def test_metadata_and_conflicting_duplicates(self):
        self.assertEqual(compare(target(), [field("0", period="2022-12-31", scope="parent", currency="USD")])[:3],
                         (0, 1, ["period", "scope", "currency"]))
        self.assertEqual(compare(target(), [field("0", unit="shares")])[:3], (0, 1, ["scale"]))
        self.assertEqual(compare(target(), [field("0", statement="income_statement")])[:3], (0, 0, ["mapping"]))
        self.assertEqual(compare(target(), [field("0"), field("1")])[:3], (0, 1, ["mapping"]))
        self.assertEqual(compare(target(), [field("0", period="2022-12-31"), field(None)])[:2], (0, 0))
        self.assertEqual(compare(target(), [field("0"), field("0")])[:2], (1, 1))

    def test_end_to_end(self):
        work = LOCAL / "work/dev-r00-score"
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            run = Path(tmp)
            gold_path = run / "reference.jsonl"
            ids = ("fixture-A", "fixture-B")
            rows = [{"case_id": c, "issuer_id": c, "pdf_sha256": "fixture"} for c in ids]
            jsonl(run / "cases.jsonl", rows)
            gold = [{**target(), "case_id": c, "issuer_id": c} for c in ids]
            gold.append({**gold[0], "concept": "cash_end_of_period", "statement": "cash_flow_statement"})
            jsonl(gold_path, gold)
            def pred(case, arm):
                failed = case == "fixture-A" and arm == "R-P"
                return {"case_id": case, "arm_id": arm, "attempt": 1, "run_id": "fixture-only",
                        "protocol_version": "fixture", "exp_id": "R00-pilot", "input_sha256": "fixture",
                        "status": "failed" if failed else "completed", "result": None if failed else [field("0")]}
            predictions = [pred(c, a) for c in ids for a in ("R-U", "R-P")]
            jsonl(run / "predictions.jsonl", predictions)
            (run / "requests.jsonl").touch()
            cmd = [sys.executable, "-B", str(LOCAL / "src/score_r00.py"), "--run-dir", str(run),
                   "--reference", str(gold_path)]
            subprocess.run(cmd, check=True, capture_output=True)
            rows = list(csv.DictReader((run / "summary.csv").read_text().splitlines()))
            totals = {(r["arm_id"], r["stratum"], r["metric_id"]): r for r in rows}
            self.assertEqual(totals["R-U", "company_macro", "strict_accuracy"]["value"], "0.75")
            self.assertEqual(totals["R-U", "all", "strict_accuracy"]["denominator"], "3")
            self.assertEqual(totals["R-P", "all", "strict_accuracy"]["n_failed"], "1")
            self.assertEqual(totals["R-P", "all", "strict_accuracy"]["numerator"], "1")
            self.assertEqual(len((run / "scores.jsonl").read_text().splitlines()), 12)
            self.assertEqual(len((run / "diffs.jsonl").read_text().splitlines()), 3)
            first = (run / "scores.jsonl").read_bytes()
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            self.assertEqual((run / "scores.jsonl").read_bytes(), first)


if __name__ == "__main__":
    unittest.main()
