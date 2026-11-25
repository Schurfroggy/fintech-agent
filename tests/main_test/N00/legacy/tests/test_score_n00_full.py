"""Independent synthetic citation tests; no real prediction or hosted model."""
import sys
import unittest
from copy import deepcopy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from score_n00_full import score_target


def fixture(kind='pdf'):
    target={'case_id':'fixture','target_id':'fixture:total_assets','canonical_name':'total_assets',
        'statement':'balance_sheet','scope':'consolidated','period_end':'2025-12-31',
        'source_sha256':'fixture-source','evidence':{'kind':'pdf','physical_pdf_page':12,
        'text':'资产总计 100 90'},'accepted_equivalent_evidence':[]}
    fact={'fact_id':'f1','canonical_name':'total_assets','statement':'balance_sheet',
          'consolidation_scope':'consolidated','is_comparative':False}
    reader={'report':{'statements':[{'facts':[fact]}]}}
    ev={'id':'p12-l5-c1','page':12,'line':5,'text':'资产总计 100 90',
        'section':'合并资产负债表','column':'2025年12月31日','anchor':None}
    if kind=='html':
        target['evidence']={'kind':'html','inline_anchor':'f-23','column_period':'2025-12-31'}
        target['accepted_equivalent_evidence']=[{'inline_anchor':'f-99'}]
        ev.update(id='ix-f-23',anchor='f-23',column='2025-12-31',text='Total assets 100 90')
    cell={'fact_id':'f1','statement':'balance_sheet','scope':'consolidated',
          'period_end':'2025-12-31','year':2025,'evidence':deepcopy(ev)}
    rule={'kind':'rule','target_id':'BS1','rule_id':'BS1','candidate_fact_ids':{'total_assets':['f1']},'evidence':[deepcopy(ev)]}
    ff={'kind':'fact','target_id':'f1','fact_id':'f1','evidence':[deepcopy(ev)]}
    methods={'shared':{'source':{'sha256':'fixture-source'},'cells':[cell]},
        'arms':{'N-R':{'findings':[rule]},'N-A':{'findings':[ff,deepcopy(rule)]}}}
    return reader,methods,target


class TestN00Location(unittest.TestCase):
    def test_exact_pdf_and_unrelated_numeric_row_rejected(self):
        reader,m,t=fixture()
        self.assertEqual(score_target(reader,m,'N-R',t)['score'],1)
        m['arms']['N-R']['findings'][0]['evidence'][0]['text']='负债合计 100 90'
        self.assertEqual(score_target(reader,m,'N-R',t)['score'],0)

    def test_wrong_column_and_wrong_source_fail(self):
        reader,m,t=fixture()
        m['arms']['N-R']['findings'][0]['evidence'][0]['id']='p12-l5-c2'
        self.assertEqual(score_target(reader,m,'N-R',t)['score'],0)
        reader,m,t=fixture()
        m['shared']['source']['sha256']='different-source'
        self.assertEqual(score_target(reader,m,'N-A',t)['score'],0)

    def test_nr_does_not_gain_na_fact_evidence(self):
        reader,m,t=fixture()
        m['arms']['N-R']['findings'][0]['evidence']=[]
        m['arms']['N-A']['findings'][1]['evidence']=[]
        self.assertEqual(score_target(reader,m,'N-R',t)['score'],0)
        self.assertEqual(score_target(reader,m,'N-A',t)['score'],1)
        m['arms']['N-A']['findings'][0]['fact_id']='unrelated-fact'
        self.assertEqual(score_target(reader,m,'N-A',t)['score'],0)

    def test_html_primary_anchor_and_unadjudicated_alternative(self):
        reader,m,t=fixture('html')
        self.assertEqual(score_target(reader,m,'N-R',t)['score'],1)
        for e in [m['shared']['cells'][0]['evidence'],m['arms']['N-R']['findings'][0]['evidence'][0]]:
            e.update(id='ix-f-99',anchor='f-99')
        scored=score_target(reader,m,'N-R',t)
        self.assertEqual(scored['score'],0)
        self.assertEqual(len(scored['equivalent_candidates_unadjudicated']),1)
        m['arms']['N-R']['findings'][0]['evidence'][0]['column']='2024-12-31'
        self.assertEqual(score_target(reader,m,'N-R',t)['score'],0)


if __name__=='__main__':
    unittest.main()
