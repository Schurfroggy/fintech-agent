import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import e00_numeric_probe as probe


class NumericProbeTests(unittest.TestCase):
    def setUp(self):
        self.reg={"previous_run_id":"v2","prior_run_ids":[probe.PRIOR,"v2"],
                  "prior_request_ids":{probe.PRIOR:"a","v2":"b"}}
        self.key={"protocol_version":probe.PROTO,"exp_id":"E00-pilot","run_id":"probe",
                  "case_id":probe.CID,"arm_id":probe.ARM,"attempt":3}
        self.prior=[{**self.key,"step":1,"attempt":i,"run_id":rid,"request_id":self.reg["prior_request_ids"][rid],
                     "event_type":"settled","usage":{"total_tokens":20}} for i,rid in enumerate(self.reg["prior_run_ids"],1)]

    def test_lineage_and_duplicate(self):
        self.assertEqual(probe.probe_lineage(self.key,self.reg,self.prior),[])
        for events in (self.prior[:1],self.prior+[self.prior[0]|{"run_id":"probe-other","attempt":3}],
                       [self.prior[0],self.prior[1]|{"request_id":"changed"}]):
            with self.assertRaises(probe.BudgetStop):
                probe.probe_lineage(self.key,self.reg,events)

    def test_all_version_limits(self):
        self.assertIsNone(probe.preflight_budget(self.prior,100))
        self.assertEqual(probe.preflight_budget(self.prior,6500),"input_limit")
        self.assertEqual(probe.preflight_budget(self.prior*16,100),"request_count_limit")
        self.assertEqual(probe.preflight_budget(self.prior+[self.prior[0]|{"exp_id":"N01-pilot"}]*46,100),"request_count_limit")
        for tokens,expected in [(93116,"token_review_threshold"),(190000,"hard_token_limit")]:
            self.assertEqual(probe.preflight_budget([self.prior[0]|{"usage":{"total_tokens":tokens}}],100),expected)
        self.assertEqual(probe.preflight_budget([self.prior[0]|{"event_type":"usage_unknown","reservation":{"total_tokens":6884}}],100),
                         "previous_unsettled_or_contract_violation")

    def test_real_reservation_no_network(self):
        engine=probe.numeric_transport(self.reg)
        with tempfile.TemporaryDirectory() as tmp,patch.object(probe.transport.old,"_history",return_value=self.prior):
            run=Path(tmp)/self.key["run_id"]
            run.mkdir()
            body=engine.make_body([{"role":"user","content":"offline"}],probe.ARM)
            event,saved=engine.reserve_or_replay(run,self.key,1,body,100,self.reg,time.monotonic()+3)
            self.assertIsNone(saved)
            record=probe.read_rows(run/"requests.jsonl")[0]
            self.assertEqual(record["attempt"],3)
            self.assertEqual(record["method_version"],probe.VERSION)
            self.assertEqual(record["prior_run_ids"],self.reg["prior_run_ids"])
            self.assertEqual(record["previous_run_id"],"v2")
            self.assertEqual(event["reservation"]["total_tokens"],6884)
            self.assertEqual(body["max_tokens"],384)
