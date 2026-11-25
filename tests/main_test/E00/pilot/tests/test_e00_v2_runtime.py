import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/"src"))
import e00_v2_online as online
from run_e00_v2 import case_key,finish_instruction
from run_common import json_out
from protocol_guards import canonical_json

class BudgetRegression(unittest.TestCase):
    def setUp(self):
        w=BASE/"work"/"dev-e00-v2-runtime"
        w.mkdir(exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=w)
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.run=self.base/"runs"/"E00-pilot-fixture"
        self.run.mkdir(parents=True)
        self.reg={"run_id":self.run.name,"case_order":["a","b"],"calibration_case_ids":["a"],"previous_run_id":"old"}
        self.key=case_key(self.run,self.reg,"b","E-F1")
        self.body=online.make_body([{"role":"user","content":"fixture"}],"E-F1")

    def reserve(self,count=120):
        return online.reserve_or_replay(self.run,self.key,1,self.body,count,self.reg,time.monotonic()+10)

    def test_legacy_costs_and_cross_version_identity(self):
        old=[{"exp_id":"E00-pilot","case_id":"a","arm_id":"E-F1","attempt":1,"run_id":"old",
              "event_type":"settled","usage":{"total_tokens":100}}]
        self.assertEqual(online.check_attempt(case_key(self.run,self.reg,"a","E-F1"),self.reg,old),[])
        self.assertEqual(online.allowance(old)["requests_left"],31)
        alien=dict(old[0],run_id="other")
        with self.assertRaisesRegex(online.BudgetStop,"already_attempted"):
            online.check_attempt(case_key(self.run,self.reg,"a","E-F1"),self.reg,old+[alien])
        with self.assertRaises(ValueError):
            online.check_attempt(self.key|{"attempt":2},self.reg,old)
        self.assertEqual(online.allowance(old*32)["requests_left"],0)

    def test_limit_override_and_replay(self):
        with self.assertRaisesRegex(online.BudgetStop,"input_limit"):
            self.reserve(6437)
        event,saved=self.reserve(6436)
        self.assertIsNone(saved)
        self.assertEqual(event["reservation"],{"prompt_tokens":6500,"completion_tokens":384,"total_tokens":6884})
        self.assertEqual(event["method_version"],"e00-v2")
        with self.assertRaisesRegex(online.ServiceStop,"previous_request_unresolved"):
            self.reserve(6436)
        target=(self.run/event["request_path"]).with_name("response.json")
        result={"id":"fixture","usage":{"prompt_tokens":6436,"completion_tokens":12,"total_tokens":6448}}
        json_out(target,result)
        settled=event|{"status":"completed","event_type":"settled","usage":result["usage"],"response_id":"fixture",
                       "contract_violations":[],"response_path":str(target.relative_to(self.run))}
        online.old._append(self.run/"requests.jsonl",settled)
        self.assertEqual(self.reserve(6436)[1],result)
        self.assertEqual(len((self.run/"requests.jsonl").read_text().splitlines()),2)

    def test_unknown_and_review_block(self):
        history=[{"event_type":"usage_unknown","reservation":{"total_tokens":123},
                  "exp_id":"N01-pilot","case_id":"other","arm_id":"N-L"}]
        with patch.object(online.old,"_history",return_value=history):
            with self.assertRaisesRegex(online.BudgetStop,"previous_unsettled"):
                self.reserve()
        used=dict(history[0],event_type="settled",usage={"total_tokens":93116})
        with patch.object(online.old,"_history",return_value=[used]):
            with self.assertRaisesRegex(online.BudgetStop,"token_review_threshold"):
                self.reserve()
        self.assertFalse((self.run/"online_raw").exists())

    def test_two_optional_calls_and_persisted_instruction(self):
        from run_e00_v2 import EXP
        # Use an isolated run-local ledger, and redirect only the working directory reference.
        rw=self.base/"work"/self.run.name/"b"/"E-A1"
        rw.mkdir(parents=True)
        p=self.run/"requests.jsonl"
        sample={"arm_id":"E-A1","step":3}
        p.write_text("".join(canonical_json(sample|{"request_id":s})+"\n" for s in ("a","b")))
        with patch("run_e00_v2.EXP",self.base):
            self.assertTrue(finish_instruction(self.run,"b","E-A1",1))
            p.write_text("")
            self.assertTrue(finish_instruction(self.run,"b","E-A1",1))
            self.assertTrue(finish_instruction(self.run,"b","E-A1",2))

if __name__=="__main__":
    unittest.main()
