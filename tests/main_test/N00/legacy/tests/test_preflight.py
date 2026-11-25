"""Use project Python with -B and unittest; all fixtures live under work/dev-harness."""

import csv
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

EXPERIMENTS = Path(__file__).resolve().parents[1]
ROOT = EXPERIMENTS.parent
sys.path.insert(0, str(EXPERIMENTS / "src"))
from protocol_guards import BudgetExceeded, ReservationBook, input_fingerprint, publish_json_once, visible_claim
from validate_preflight import SUMMARY_FIELDS, file_hash, validate


def write_lines(path, values):
    path.write_text("".join(json.dumps(row) + "\n" for row in values), encoding="utf-8")


class OfflineProtocolTest(unittest.TestCase):
    def setUp(self):
        work = EXPERIMENTS / "work/dev-harness"
        work.mkdir(parents=True, exist_ok=True)
        temporary = TemporaryDirectory(dir=work)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_fixed_input_fingerprint(self):
        self.assertEqual(input_fingerprint({"scale": 1000, "value": 0}), input_fingerprint({"value": 0, "scale": 1000}))

    def test_zero_and_missing_are_distinct(self):
        self.assertNotEqual(input_fingerprint({"value": 0}), input_fingerprint({"value": None}))
        self.assertNotEqual(input_fingerprint({"value": None}), input_fingerprint({}))

    def test_labels_are_excluded_from_visible_claim(self):
        prompt = visible_claim({"statement": "A grew.", "entailment_label": "gold_only",
                                "relevant_context": ["secret_id"], "explanation": "gold_only"},
                               [{"id": "p1", "text": "In 2025...", "entailment_label": "gold_only"}])
        self.assertEqual(prompt, {"statement": "A grew.", "evidence_pool": [{"id": "p1", "text": "In 2025..."}]})
        with self.assertRaises(ValueError):
            visible_claim({"statement": "claim"}, [{"id": "p1", "text": {"answer": "gold_only"}}])

    def test_over_budget_skips_dispatch(self):
        book, dispatches = ReservationBook(10), []
        with self.assertRaises(BudgetExceeded):
            book.reserve("r1", 8, 5)
            dispatches.append("r1")
        self.assertEqual(dispatches, [])
        self.assertEqual(book.used, 0)

    def test_timeout_holds_reservation(self):
        book = ReservationBook(10)
        book.reserve("r1", 4, 5)
        book.settle("r1", None)
        with self.assertRaises(BudgetExceeded):
            book.reserve("r2", 1, 1)
        book.settle("r1", 5)
        book.reserve("r2", 3, 2)
        book.settle("r2", 5)
        self.assertEqual(book.used, 10)

    def test_retry_preserves_first_output(self):
        path = self.folder / "attempt-1.json"
        publish_json_once(path, {"attempt": 1, "status": "failed"})
        saved = path.read_bytes()
        with self.assertRaises(FileExistsError):
            publish_json_once(path, {"attempt": 2, "status": "completed"})
        self.assertEqual(path.read_bytes(), saved)
        publish_json_once(self.folder / "attempt-2.json", {"attempt": 2})

    def fixture(self):
        run = self.folder
        version = {"protocol_version": "finreader-pilot/1.0", "exp_id": "N00-pre", "run_id": "fixture-only"}
        publish_json_once(run / "manifest.json", version)
        (run / "report.md").write_text("fixture-only 样例，非正式成绩。")
        files = {"300750": ["annual-reports-10/reports/300750-CATL-2025.pdf"],
                 "GOOGL": ["annual-reports-10/xbrl/GOOGL-FY2025-10-K.xml",
                           "annual-reports-10/reports/GOOGL-ALPHABET-FY2025-10-K.html"]}
        cases, predictions, scores, summary = [], [], [], []
        for issuer, paths in files.items():
            stratum = "US" if issuer == "GOOGL" else "CN"
            sources = [{"path": f, "sha256": file_hash(ROOT / f)} for f in paths]
            cases.append(dict(exp_id="N00-pre", case_id=issuer, issuer_id=issuer, stratum=stratum, sources=sources))
            key = dict(version, case_id=issuer, arm_id="fixture", attempt=1)
            raw = f"{issuer}.json"
            publish_json_once(run / raw, {"fixture": True})
            predictions.append(dict(key, status="completed", input_sha256=input_fingerprint(sources),
                                    result={"fixture": True}, raw_output_path=raw, evidence=[], elapsed_ms=5, error_code=None))
            scores.append(dict(key, status="scored", metric_id="identity", target_id=issuer, score=1,
                               numerator=1, denominator=1, unit="ratio"))
            summary.append(dict(version, arm_id="fixture", metric_id="identity", stratum=stratum, n_planned=1,
                                n_attempted=1, n_completed=1, n_failed=0, n_pending=0, numerator=1, denominator=1,
                                value=1, unit="ratio"))
        write_lines(run / "cases.jsonl", cases)
        write_lines(run / "predictions.jsonl", predictions)
        write_lines(run / "requests.jsonl", [])
        write_lines(run / "scores.jsonl", scores)
        with (run / "summary.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=SUMMARY_FIELDS)
            writer.writeheader()
            writer.writerows(summary)
        return cases

    def test_complete_fixture_and_outbound_request(self):
        self.fixture()
        self.assertEqual(validate(self.folder)["cases"], 2)
        write_lines(self.folder / "requests.jsonl", [{"request_id": "prohibited"}])
        with self.assertRaisesRegex(ValueError, "offline requests"):
            validate(self.folder)

    def test_raw_source_hash_mismatch(self):
        cases = self.fixture()
        cases[1]["sources"][0]["sha256"] = "0" * 64
        write_lines(self.folder / "cases.jsonl", cases)
        with self.assertRaisesRegex(ValueError, "hash disagrees"):
            validate(self.folder)

    def test_duplicated_predictions_and_invalid_summary(self):
        self.fixture()
        predictions = self.folder / "predictions.jsonl"
        saved = predictions.read_bytes()
        predictions.write_bytes(saved * 2)
        with self.assertRaisesRegex(ValueError, "duplicate prediction"):
            validate(self.folder)
        predictions.write_bytes(saved)
        summary = self.folder / "summary.csv"
        summary.write_text(summary.read_text().replace(",0,0,1,1,1,ratio", ",0,0,1,2,1,ratio"))
        with self.assertRaisesRegex(ValueError, "wrong denominator"):
            validate(self.folder)


if __name__ == "__main__":
    unittest.main()
