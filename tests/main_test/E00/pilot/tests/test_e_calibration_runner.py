"""Exercise the two- and three-step E00 paths with synthetic evidence and no network."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

EXP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(EXP/"src"))
import run_e_calibration as e


class CalibrationFixture(unittest.TestCase):
    def setUp(self):
        work=EXP/"work/dev-e00-runner"
        work.mkdir(exist_ok=True)
        tmp=TemporaryDirectory(dir=work); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.run=self.root/"runs"/"E00-fixture"; self.run.mkdir(parents=True)
        (self.run/"predictions.jsonl").write_text("")
        self.visible={"claim":"Cash equals 123","report":"Synthetic 10-K","documents":[
            {"id":f"C{i}","source_id":i,"type":"paragraph","text":f"Cash equals {i}."} for i in range(13)]}
        self.case={"exp_id":"E00-pilot","case_id":"fixture","visible_path":"source.json","source_sha256":"fixture"}
        (self.root/"source.json").write_text(json.dumps(self.visible))
        for name,val in [("EXP",self.root),("ROOT",self.root)]:
            ctx=patch.object(e,name,val); ctx.start(); self.addCleanup(ctx.stop)

    def exercise(self, extra):
        arm="E-A1"
        msgs,ids=e.selector_messages(self.visible)
        path=self.root/"work"/self.run.name/"fixture"/arm; path.mkdir(parents=True)
        (path/"step-1-input.json").write_text(json.dumps({
            "messages":msgs,"source_ids":ids,"input_sha256":e.input_fingerprint(msgs)}))
        first,second=ids[:2]
        replies=[{"request_ids":[first]}]
        if extra:
            replies.append({"request_ids":[second]})
        replies.append({"label":"entailed","evidence_ids":[first],"operands":[],"calculation":None})
        def invoke(run,key,messages,api_key,*,step,deadline):
            if step>1:self.assertTrue(any(m["role"]=="assistant" for m in messages))
            return {"id":str(step),"choices":[{"message":{"content":json.dumps(replies[step-1])}}]}
        with patch.object(e,"invoke",side_effect=invoke) as fake:
            self.assertIsNone(e._measure(self.run,self.case,arm,"fixture"))
            self.assertEqual(fake.call_count,len(replies))
        pred=e.read_rows(self.run/"predictions.jsonl")[0]
        self.assertEqual(pred["status"],"completed")
        self.assertEqual(pred["evidence"],[first])

    def test_open_then_answer(self):
        self.exercise(False)

    def test_open_request_more_then_answer(self):
        self.exercise(True)
