"""No credential files or network. Budget tests use an isolated run collection."""
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

LOCAL = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(LOCAL/"src"))
import n01_online as online

class FakeResponse:
    status_code = 200
    def __init__(self, reasoning=False):
        self.reasoning = reasoning
    def json(self):
        return {"id":"fixture","model":online.MODEL,
                "usage":{"prompt_tokens":23,"completion_tokens":4,"total_tokens":27,
                         "completion_tokens_details":{"reasoning_tokens":int(self.reasoning)}},
                "choices":[{"message":{"content":"ok","reasoning_content":"thinking" if self.reasoning else None}}]}

class OnlineLedgerTest(unittest.TestCase):
    def setUp(self):
        work = LOCAL/"work"/"dev-siliconflow"; work.mkdir(parents=True,exist_ok=True)
        tmp = TemporaryDirectory(dir=work); self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.run = root/"runs"/"fixture"; self.run.mkdir(parents=True)
        localpatch = patch.object(online,"LOCAL",root); localpatch.start(); self.addCleanup(localpatch.stop)
        self.k = dict(protocol_version="finreader-pilot/1.0",run_id="fixture",exp_id="N01-pilot",
                      case_id="public-fixture",arm_id="N-L",attempt=1)
        self.messages = [{"role":"system","content":"Audit."},{"role":"user","content":"Balance 4."}]
    def go(self):
        return online.invoke(self.run,self.k,self.messages,"fixture-only")
    def test_complete_then_refuse_duplicate(self):
        with patch.object(online,"_post",return_value=FakeResponse()) as post:
            self.assertEqual(online.count_prompt(self.messages),23)
            self.assertEqual(self.go()["usage"]["total_tokens"],27)
            self.assertRaises(online.BudgetStop,self.go)
            self.assertEqual(post.call_count,1)
        rows = [json.loads(x) for x in (self.run/"requests.jsonl").read_text().splitlines()]
        self.assertEqual([r["event_type"] for r in rows],["reserved","settled"])
        self.assertEqual(rows[-1]["usage"]["completion_tokens"],4)
        self.assertEqual(rows[-1]["reservation"]["total_tokens"],3980)
    def test_timeout_never_redispatched(self):
        with patch.object(online,"_post",side_effect=TimeoutError) as post:
            self.assertRaises(online.ServiceStop,self.go)
            self.assertRaises(online.BudgetStop,self.go)
            self.assertEqual(post.call_count,1)
        row = online._history(self.run.parent)[0]
        self.assertEqual(row["event_type"],"usage_unknown")
        self.assertIsNone(row["usage"])
    def test_oversized_message_never_leaves(self):
        self.messages[1]["content"]="table1234 "*5000
        with patch.object(online,"_post") as post:
            self.assertRaises(online.BudgetStop,self.go)
            post.assert_not_called()
            self.assertFalse((self.run/"requests.jsonl").exists())
    def test_cross_run_soft_and_hard_stops(self):
        # Limit changes are fixture-only, to exercise both thresholds with a single completed request.
        with patch.object(online,"_post",return_value=FakeResponse()) as post:
            self.go()
            self.run=self.run.parent/"other"; self.run.mkdir()
            self.k.update(run_id="other",exp_id="E00-pilot",arm_id="E-F1")
            with patch.object(online,"REVIEW",3400): self.assertRaisesRegex(online.BudgetStop,"review_threshold",self.go)
            with patch.object(online,"HARD",3400): self.assertRaisesRegex(online.BudgetStop,"hard_token_limit",self.go)
            self.assertEqual(post.call_count,1)
    def test_reasoning_violation_settles_then_blocks_other_case(self):
        with patch.object(online,"_post",return_value=FakeResponse(reasoning=True)) as post:
            self.assertRaisesRegex(online.ServiceStop,"reasoning_present",self.go)
            self.k["case_id"]="other-fixture"
            self.assertRaisesRegex(online.BudgetStop,"provider_contract_review",self.go)
            self.assertEqual(post.call_count,1)
    def test_multistep_and_one_shot_limit(self):
        self.k.update(exp_id="E00-pilot",arm_id="E-A1")
        with patch.object(online,"_post",return_value=FakeResponse()) as post:
            for step in range(1,4):
                online.invoke(self.run,self.k,self.messages,"fixture-only",step=step)
            with self.assertRaises(online.BudgetStop):
                online.invoke(self.run,self.k,self.messages,"fixture-only",step=4)
            self.assertEqual(post.call_count,3)
