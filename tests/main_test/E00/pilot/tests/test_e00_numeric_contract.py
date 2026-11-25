import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import e00_numeric_contract as methods

class NumericalContractTests(unittest.TestCase):
    def setUp(self):
        self.visible={"claim":"A synthetic quantity.","report":"example",
                      "documents":[{"id":"C1","source_id":1,"type":"table","text":"Size | 1,000 | 2.50 | (30) | 65"},
                                   {"id":"C2","source_id":2,"type":"paragraph","text":"The size was 8."}]}
        self.answer={"y":"refuted","e":["C1","C2"],"o":[["C1","units",[1000,"2.50",-30]],["C2","units",[8]]],
                     "c":"sum(G1)-G2[1]","r":"964.50"}

    def decode(self,**changes):
        return methods.decode(json.dumps(self.answer|changes),["C1","C2"],self.visible)

    def test_complete_citation_and_exact_calculation(self):
        r=self.decode()
        self.assertEqual(r['calculation'],"sum(G1)-G2[1] = 964.50")
        self.assertEqual([x['value'] for x in r['operands']],["1000","2.50","-30","8"])
        self.assertEqual(self.decode(o=[["C1","units",[65]],["C2","units",[8]]],c="round(G1[1]/G2[1],2)",r="8.12")['label'],"refuted")

    def test_reject_ungrounded_or_inconsistent_arithmetic(self):
        for k,v in [('r','39'),('o',[]),('c',''),('e',[]),('c','sum(G3)'),('c','G1[0]'),
                    ('c','1'),('c','sum(G1)'),('c','abs(sum(G1))'),('c','2**100'),
                    ('c','G1[1].numerator'),('c','round(G1[1],20)'),('c','sum(G1)/(G2[1]-G2[1])')]:
            with self.subTest(k=k,v=v), self.assertRaises(ValueError):
                self.decode(**{k:v})
        for values in ([1000,"2.60",-30],[1000,"2.50",30], [1000,1000]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.decode(o=[["C1","units",values]],c="sum(G1)",r="1")

    def test_review_and_visible_only(self):
        self.assertEqual(self.decode(y="review",o=[],c=None,r=None)['label'],"review")
        with self.assertRaises(ValueError):
            self.decode(y="review",r="4")
        with self.assertRaises(ValueError):
            methods.decode(json.dumps(self.answer),["C1"],self.visible)
        messages, ids=methods.fixed_messages(self.visible)
        self.assertIn(self.visible['documents'][0]['text'],messages[1]['content'])
        self.assertEqual(set(ids),{"C1","C2"})

if __name__=="__main__":
    unittest.main()
