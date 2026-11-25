"""Unpaid tests of the v2 wire format, complete evidence, and rejection of broken outputs."""
import json
import sys
import unittest
from pathlib import Path

LOCAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LOCAL / "src"))

import e00_calibration as v1
import e00_v2_methods as v2
from prepare_n01_tokenizer import DEST
from tokenizers import Tokenizer


class E00ResponseTests(unittest.TestCase):
    def test_complete_legacy_record_and_grouped_precision(self):
        raw = '{"y":"refuted","e":["C1","C2"],"o":[["C1","USD",[9007199254740993,1.0200,-120]],["C2","USD",["1,000"]]],"c":"sum(G1)>sum(G2)"}'
        actual = v2.decode_answer(raw, ["C1", "C2"])
        self.assertEqual([o["value"] for o in actual["operands"]], ["9007199254740993", "1.0200", "-120", "1,000"])
        self.assertEqual([o["evidence_id"] for o in actual["operands"]], ["C1","C1","C1","C2"])
        self.assertEqual(v2.decode_answer(json.dumps(actual), ["C1","C2"]), actual)

    def test_no_guessing_from_truncated_or_unavailable_evidence(self):
        for raw in ('{"y":"entailed","e":["C1"]', '{"y":"review","y":"refuted","e":[],"o":[],"c":null}',
                    '{"y":"refuted","e":["C9"],"o":[],"c":null}',
                    '{"y":"refuted","e":["C1"],"o":[["C2","EUR",[3]]],"c":null}',
                    '{"y":"refuted","e":["C1"],"o":[["C1","EUR",[NaN]]],"c":null}',
                    '{"y":"refuted","e":["C1"],"o":[["C1","EUR",[1]],["C1","EUR",[1]]],"c":null}',
                    '{"request_ids":["C9"]}'):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    v2.decode_answer(raw, ["C1"], ["C2"])
        self.assertEqual(v2.decode_answer('{"request_ids":["C2"]}', ["C1"], ["C2"]), {"request_ids":["C2"]})

    def test_frozen_visible_inputs_preserve_the_same_ranked_sources_and_full_text(self):
        for path in sorted((LOCAL/"manifests/e00-v1/visible").glob("*.json")):
            visible = json.loads(path.read_text())
            old, old_ids = v1.fixed_messages(visible)
            new, ids = v2.fixed_messages(visible)
            self.assertEqual(ids, old_ids)
            self.assertEqual(new[1]["content"].removesuffix(v2.FINAL), old[1]["content"].removesuffix(v1.FINAL))
            old, old_ids = v1.selector_messages(visible)
            new, ids = v2.selector_messages(visible)
            self.assertEqual(ids, old_ids)
            self.assertEqual(new[1]["content"].removesuffix(v2.SELECT), old[1]["content"].removesuffix(v1.SELECT))
            reply = json.dumps({"request_ids":ids[:1]})
            turns = v2.answer_messages(visible, new, reply, ids[:1])
            self.assertEqual(turns[:-2], new)
            self.assertEqual(turns[-2]["content"], reply)
            self.assertIn(v1.evidence(visible,ids[:1]), turns[-1]["content"])

    def test_dense_operand_list_fits_registered_cap(self):
        numbers = [123456+i for i in range(20)]
        compact={"y":"refuted","e":["C7"],"o":[["C7","units",numbers]],"c":"sum(G1)=2469310"}
        legacy=v2.decode_answer(json.dumps(compact),["C7"])
        tokenizer=Tokenizer.from_file(str(DEST/"tokenizer.json"))
        def tokens(obj):
            text=json.dumps(obj,separators=(',',':'))
            return len(tokenizer.encode(text,add_special_tokens=False).ids)
        self.assertLess(tokens(compact),384)
        self.assertLess(tokens(compact),tokens(legacy))


if __name__ == "__main__":
    unittest.main()
