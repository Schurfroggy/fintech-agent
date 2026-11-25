"""Independent source-cell and Reader fixtures exercise the native fault path."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from decimal import Decimal

EXP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(EXP/'src'))
sys.path.insert(0,str(EXP.parent/'src'))

from e07_full_methods import LocalTransport,run_e07_scenario
from finreader.audit.config import VllmConfig
from finreader.audit.models import DraftPlan
from finreader.audit.models import Cell,Evidence
from finreader.audit.filing import Filing
from finreader.audit.planner import PlannerError,VllmPlanModel
from finreader.filing_source import PdfSource
from finreader.models.result import ReaderResult


def fixture(directory):
    # The parser is an explicitly synthetic boundary in this unit fixture.
    # Formal E07 uses the real native PDF/HTML index on the ten reports.
    source=directory/'invented-source.fixture'
    source.write_text('Independent source: assets 100; revenue 120; operating cash flow 20; FY2025.')
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    specs=[('balance_sheet','total_assets','资产总计','100',1),
           ('income_statement','operating_revenue','营业收入','120',2),
           ('cash_flow_statement','net_cash_from_operating_activities','经营活动产生的现金流量净额','20',3)]
    statements=[]
    for i,(statement,concept,label,value,page) in enumerate(specs):
        location={'file':source.name,'page':page}
        fact={'fact_id':f'fixture-{concept}','statement':statement,'canonical_name':concept,
            'original_name':label,'value':value,'raw_value_text':value,'currency':'CNY','unit':'currency',
            'scale':1,'raw_value':value,'period_type':'instant' if i==0 else 'duration',
            'period_start':None if i==0 else '2025-01-01','period_end':'2025-12-31','fiscal_year':2025,
            'consolidation_scope':'consolidated','source':location,'extraction_method':'manual',
            'evidence':[{'evidence_id':f'fixture-{i}','location':location,'original_text':f'{label} {value}',
                         'parser':'independently-specified-fixture','extraction_method':'manual'}]}
        statements.append({'statement':statement,'title':label,'scope':'consolidated',
                           'currency':'CNY','scale':1,'facts':[fact]})
    reader=ReaderResult.model_validate({'run_id':'invented-e07-reader','generated_at':'2026-11-24T00:00:00Z',
        'status':'success','report':{'report_id':'invented-e07-report','company_name':'示例公司','fiscal_year':2025,
            'document':{'file':source.name,'format':'pdf','file_size_bytes':source.stat().st_size,
                        'sha256':digest,'company_name':'示例公司','fiscal_year':2025,'period_end':'2025-12-31'},
            'statements':statements}})
    rp=directory/'input.json'
    rp.write_text(reader.model_dump_json(indent=2))
    return rp,PdfSource(source,digest)


class SyntheticFiling(Filing):
    def __init__(self,source):
        self.year=2025
        self.fiscal_ends={2025:'2025-12-31',2024:'2024-12-31'}
        self.normalized_reader_scale=None
        self.currency='CNY'
        specs=[('balance_sheet','total_assets','资产总计','100',1),
               ('income_statement','operating_revenue','营业收入','120',2),
               ('cash_flow_statement','net_cash_from_operating_activities','经营活动产生的现金流量净额','20',3)]
        self.cells=[Cell(Evidence(f'fixture-{concept}',page,1,f'{label} {value}',column='2025年12月31日'),
                         statement,'consolidated',label,2025,'2025-12-31',Decimal(value),1,'CNY','currency',
                         None if statement=='balance_sheet' else '2025-01-01')
                    for statement,concept,label,value,page in specs]
        self.concepts={id(c):spec[1] for c,spec in zip(self.cells,specs)}
        self.evidence={c.evidence.id:c.evidence for c in self.cells}

    def matching_cells(self,fact,year):
        return [c for c in self.cells if self.concepts[id(c)]==fact['canonical_name'] and c.year==year]

    def search(self,query):
        return [c.evidence for c in self.cells if query in c.label]


class TestE07Methods(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base=EXP/'work/e07-fixture-tests'
        base.mkdir(parents=True,exist_ok=True)
        cls.tmp=tempfile.TemporaryDirectory(dir=base)
        cls.root=Path(cls.tmp.name).resolve()
        cls.reader,cls.source=fixture(cls.root)
        cls.old=Path.cwd()

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls.old)
        cls.tmp.cleanup()

    def scenario(self,arm,name):
        work=self.root/name
        work.mkdir()
        os.chdir(work)
        try:
            with (patch('requests.sessions.Session.request',side_effect=AssertionError('Network boundary reached')),
                  patch('finreader.audit.workflow.Filing',SyntheticFiling)):
                return run_e07_scenario(self.reader,self.source,arm,work),work
        finally:
            os.chdir(self.old)

    def test_native_success_and_timeout_preserve_identical_numeric_results(self):
        normal,npath=self.scenario('E-S0','success')
        timeout,tpath=self.scenario('E-S1','timeout')
        self.assertEqual(normal['audit_status'],'completed',normal)
        self.assertEqual(timeout['audit_status'],'partial',timeout)
        self.assertEqual(normal['simulated_transport_calls'],3)
        self.assertEqual(timeout['simulated_transport_calls'],1)
        self.assertEqual(normal['injected_exception_count'],0)
        self.assertEqual(timeout['injected_exception_count'],1)
        self.assertEqual(normal['numeric_signature_sha256'],timeout['numeric_signature_sha256'])
        self.assertEqual(normal['facts_count'],3)
        self.assertEqual(normal['rules_count'],6)
        self.assertEqual(timeout['rules_count'],6)
        self.assertTrue(normal['reader_unchanged'] and timeout['reader_unchanged'])
        self.assertEqual((npath/'reader.json').read_bytes(),(tpath/'reader.json').read_bytes())
        self.assertEqual((npath/'reader.json').read_bytes(),self.reader.read_bytes())
        self.assertIn('ReadTimeout',(tpath/'reader.analysis.md').read_text())
        self.assertNotIn('ReadTimeout',(npath/'reader.analysis.md').read_text())
        for path in (npath,tpath):
            report=(path/'reader.analysis.md').read_text()
            for heading in ('## ReaderResult 复核','## 三表勾稽','## 草稿复核','## 原件证据'):
                self.assertIn(heading,report)
            self.assertIn(self.source.sha256,report)

    def test_timeout_is_wrapped_by_unmodified_native_query(self):
        from finreader.audit import planner
        config=VllmConfig(base_url='http://e07-local.invalid/v1',model='e07-deterministic-local-substitute')
        transport=LocalTransport('E-S1',DraftPlan(amounts=['invented']))
        with patch.object(planner.requests,'post',transport):
            with self.assertRaises(PlannerError) as caught:
                VllmPlanModel(config).query([{'role':'system','content':'name: draft-financial-analysis'}])
        self.assertEqual(type(caught.exception.__cause__).__name__,'ReadTimeout')
        self.assertEqual(len(transport.calls),1)
        self.assertEqual(transport.calls[0]['phase'],'draft')

    def test_invalid_source_rejected_before_substitute(self):
        work=self.root/'wrong-source'
        work.mkdir()
        os.chdir(work)
        try:
            with self.assertRaisesRegex(ValueError,'fingerprint'):
                run_e07_scenario(self.reader,PdfSource(self.source.path,'0'*64),'E-S0',work)
            self.assertFalse((work/'stub_calls.jsonl').exists())
        finally:
            os.chdir(self.old)


if __name__=='__main__':
    unittest.main()
