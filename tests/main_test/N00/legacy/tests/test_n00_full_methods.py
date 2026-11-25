"""Invented N00 fixtures; independent amounts exercise native rule and fact checks."""
import json
import sys
import unittest
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import n00_full_methods as method
from finreader.audit.models import Cell, Evidence


class FixtureFiling:
    year = 2025
    fiscal_ends = {2025: '2025-12-31'}
    normalized_reader_scale = None

    def __init__(self):
        amounts = {'total_assets':'100', 'total_liabilities':'60', 'total_equity':'40',
                   'total_liabilities_and_equity':'100'}
        self.cells = [Cell(Evidence(f'e{i}', 1, i, f'{key} {value}', column='2025'),
                           'balance_sheet', 'consolidated', key, 2025, '2025-12-31',
                           Decimal(value), 1, 'CNY', 'currency')
                      for i, (key, value) in enumerate(amounts.items(), 1)]

    def matching_cells(self, fact, year):
        return [c for c in self.cells if c.label == fact['canonical_name'] and c.year == year]


def fixture():
    filing = FixtureFiling()
    facts = [{'fact_id':f'f{i}', 'statement':'balance_sheet', 'canonical_name':c.label,
              'value':str(c.value), 'value_status':'present', 'period_end':'2025-12-31',
              'period_start':None, 'period_type':'instant', 'is_comparative':False,
              'consolidation_scope':'consolidated', 'currency':'CNY', 'unit':'currency',
              'scale':1, 'dimensions':{}}
             for i,c in enumerate(filing.cells,1)]
    return {'schema_version':'reader.v1.0', 'report':{'statements':[{'facts':facts}]}}, filing


class TestN00FullMethods(unittest.TestCase):
    def test_shared_cells_and_rules_are_identical_and_no_fact_outputs_in_nr(self):
        reader, filing = fixture()
        before = deepcopy(reader)
        out = method._run_with_filing(reader, filing)
        nr, na = out['arms']['N-R'], out['arms']['N-A']
        self.assertEqual(nr['shared_cells_sha256'], na['shared_cells_sha256'])
        self.assertEqual(nr['findings'], [r for r in na['findings'] if r['kind']=='rule'])
        self.assertTrue(all(r['kind']=='rule' and r['fact_id'] is None for r in nr['findings']))
        self.assertEqual([r['status'] for r in nr['findings']], ['verified','verified','review','review','review','review'])
        self.assertEqual(na['fact_findings'], 4)
        self.assertEqual(reader, before)
        self.assertEqual(out['shared']['matched_cell_count'], 4)
        self.assertEqual(out['shared']['cells'][0]['value'], '100')
        json.dumps(out, allow_nan=False)

    def test_disagreement_retains_matched_source_cell_and_detects_native_rule_delta(self):
        reader, filing = fixture()
        reader['report']['statements'][0]['facts'][0]['value'] = '110'
        out = method._run_with_filing(reader, filing)
        self.assertEqual(out['shared']['matched_cell_count'],4)
        facts=[r for r in out['arms']['N-A']['findings'] if r['kind']=='fact']
        self.assertEqual(facts[0]['status'],'difference')
        self.assertEqual(facts[0]['disclosed'],'100')
        self.assertEqual(facts[0]['original'],'110')
        self.assertEqual(facts[0]['difference'],'-10')
        self.assertEqual(out['arms']['N-R']['findings'][0]['status'],'difference')

    def test_ambiguous_cell_and_dimension_remain_review_and_outside_rule_operands(self):
        reader, filing = fixture()
        original=filing.cells[0]
        filing.cells.append(Cell(original.evidence, original.statement, original.scope,
                                  original.label, original.year, original.period_end,
                                  Decimal('200'),1,'CNY','currency'))
        out = method._run_with_filing(reader,filing)
        self.assertEqual(out['shared']['matched_cell_count'],3)
        self.assertEqual(out['arms']['N-A']['findings'][0]['status'],'review')
        self.assertEqual(out['arms']['N-R']['findings'][0]['status'],'review')
        reader, filing = fixture()
        reader['report']['statements'][0]['facts'][0]['dimensions']={'segment':'fictional'}
        out = method._run_with_filing(reader,filing)
        self.assertEqual(out['shared']['matched_cell_count'],3)
        self.assertEqual(out['arms']['N-A']['findings'][0]['status'],'review')

    def test_duplicate_fact_id_is_failure_and_nonfinite_not_serialized(self):
        reader, filing = fixture()
        reader['report']['statements'][0]['facts'][1]['fact_id']='f1'
        with self.assertRaises(ValueError): method._run_with_filing(reader,filing)
        with self.assertRaises(ValueError): method.serialize(Decimal('NaN'))


if __name__ == '__main__':
    unittest.main()
