"""Unlabeled, invented N01 method fixtures; never call a hosted model."""
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import n01_methods as m

def case(assets="100", previous="80"):
    amounts={m.BS+"total_assets":assets,m.BS+"total_liabilities":"65",m.BS+"total_equity":"35",
             m.BS+"total_liabilities_and_equity":"100",m.IS+"income_before_tax":"20",m.IS+"income_tax_expense":"5",
             m.IS+"net_income":"15",m.BS+"cash_and_equivalents":"11",m.CF+"ending_cash":"11",
             "balance_sheet.prior_year.total_assets":previous}
    return {"company":"Fixture","period":"FY2023","units":"USD million","formatted_statements":"fixture",
            "cells":[{"id":k,"period":"FY2022" if "prior_year" in k else "FY2023","statement":k.split(".")[0],
                      "label":k.split(".")[-1], "concept":k.split(".")[-1],"value":v,"line":i+1}
                     for i,(k,v) in enumerate(amounts.items())]}

class TestN01Methods(unittest.TestCase):
    def test_native_rule_and_coverage(self):
        self.assertEqual(m.rule_arm(case())["result"]["verdict"],"review")
        review=m.rule_arm(case("101"))
        bs=next(x for x in review["findings"] if x["rule_id"]=="BS1")
        self.assertEqual(bs["status"],"verified")
        out=m.rule_arm(case("110",previous="9999"))
        self.assertEqual(out["result"]["rule_ids"],["BS1","BS2"])
        self.assertEqual(out["rule_coverage"]["CF1"],False)
        self.assertNotIn("balance_sheet.prior_year.total_assets",out["result"]["evidence_ids"])
        self.assertEqual(m.rule_arm(case("110",previous="0"))["result"],out["result"])
    def test_prompts_and_ids(self):
        table=case()
        rules=m.rule_arm(table)
        direct=m.messages(table,"N-L")
        assisted=m.messages(table,"N-H",rules)
        self.assertEqual(direct[0],assisted[0])
        self.assertTrue(assisted[1]["content"].startswith(direct[1]["content"]+"\n\n"))
        self.assertIn("FY2022",direct[1]["content"])
        with self.assertRaises(ValueError): m.messages(table,"N-L",rules)
        p={"verdict":"difference","rule_ids":[],"affected_targets":["e1"],"evidence_ids":["e1","e2"]}
        result=m.normalize_response(json.dumps(p),table)
        self.assertEqual(result["affected_targets"],[m.BS+"total_assets"])
        p["evidence_ids"]=["e1000"]
        with self.assertRaises(ValueError): m.normalize_response(json.dumps(p),table)

    def test_target_rule_and_unmeasured(self):
        rule_result=m.rule_arm(case("110"))["result"]
        pred={"protocol_version":"test","run_id":"fixture","exp_id":"N01-pilot","arm_id":"N-E",
              "case_id":"x","attempt":1,"status":"completed","result":rule_result}
        ref={"case_id":"x","has_error":True,"target_id":m.BS+"total_assets"}
        def values():
            return {x["metric_id"]:x["score"] for x in m.score_case(pred,ref,"frozen","pred#1")}
        self.assertEqual(values()["target_hit"],1)
        ref["target_id"]=m.IS+"income_before_tax"
        self.assertEqual(values()["target_hit"],0)
        pred["status"]="not_run"
        self.assertIsNone(values()["target_hit"])
        self.assertEqual((values()["target_hit_lower"],values()["target_hit_upper"]),(0,1))
        ref.update(has_error=False,target_id=None)
        self.assertIsNone(values()["clean_false_alarm"])
        self.assertEqual(values()["clean_false_alarm_upper"],1)
        pred.update(status="completed",result={"verdict":"review"})
        self.assertEqual(values()["review"],1)
        self.assertEqual(values()["clean_unresolved"],1)
        pred["result"]=rule_result
        self.assertEqual(values()["clean_false_alarm"],1)

if __name__=="__main__":
    unittest.main()
