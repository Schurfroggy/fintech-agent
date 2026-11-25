"""Check source identity, label isolation, full evidence, BM25 tie breaks and bounded selection."""
import json
import sys
import unittest
from pathlib import Path

SRC=Path(__file__).resolve().parents[1]/"src"
sys.path.insert(0,str(SRC))
import e00_calibration as e
import freeze_n01 as n

class DataContracts(unittest.TestCase):
    def test_rounded_sources_and_label_isolation(self):
        records,_=n.load_official()
        self.assertEqual(len(records),108)
        audit=[json.loads(s) for s in (n.REFERENCE/"visibility.jsonl").read_text().splitlines()]
        self.assertEqual(len(audit),108)
        hidden=[a for a in audit if not a["eligible"]]
        self.assertEqual(len(hidden),3)
        for case in hidden:
            self.assertEqual(records[case["instance_id"]]["formatted_statements"],records[case["clean_instance_id"]]["formatted_statements"])
        for case in (n.VISIBLE/"visible").glob("*.json"):
            content=json.loads(case.read_bytes())
            self.assertEqual(set(content),{"company","period","units","formatted_statements","cells"})
            self.assertEqual(len(content["cells"]),len({c["id"] for c in content["cells"]}))

    def test_all_findver_labels_point_to_unaltered_evidence(self):
        gold={g["case_id"]:g for g in (json.loads(line) for line in (e.REFERENCE/"facts.jsonl").read_text().splitlines())}
        self.assertEqual(len(gold),8)
        for item in (e.VISIBLE/"visible").glob("*.json"):
            visible=json.loads(item.read_bytes())
            self.assertEqual(set(visible),{"report","claim","source_url","documents"})
            official=json.loads((e.DATA/"financial_reports"/visible["report"]).read_bytes())
            original={r["id"]:r for r in official["context"]}
            for row in visible["documents"]:
                self.assertEqual(row["text"],original[row["source_id"]]["context"])
            for source in gold[item.stem]["evidence_index"]:
                self.assertEqual(e.hashlib.sha256(original[source['source_id']]['context'].encode()).hexdigest(),source['text_sha256'])
            msg,ids=e.fixed_messages(visible)
            self.assertEqual(len(ids),5)
            for row in visible["documents"]:
                if row["id"] in ids: self.assertIn(row["text"],msg[1]["content"])

    def test_tie_break_and_response_references(self):
        v={"claim":"apples","documents":[{"text":"income","source_id":20,"id":"C20"},{"text":"income","source_id":3,"id":"C3"}]}
        self.assertEqual([r["id"] for r in e.ranked(v)],["C3","C20"])
        with self.assertRaises(ValueError):
            e.decode_selection('{"request_ids":["C20","C20"]}',["C20"])
        with self.assertRaises(ValueError):
            e.decode_answer('{"label":"entailed","evidence_ids":["C20"],"operands":[],"calculation":null}',["C3"])
        with self.assertRaises(ValueError):
            e.decode_answer('{"request_ids":["C20"]}',["C3"])
        self.assertEqual(e.decode_answer('{"request_ids":["C20"]}',["C3"],["C20"]),{"request_ids":["C20"]})

if __name__=="__main__":
    unittest.main()
