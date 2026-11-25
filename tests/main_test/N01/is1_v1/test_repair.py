"""Offline regressions for arithmetic, duration guards, and provenance gating."""
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
import pytest
from guarded_adapter import KEYS, guarded_rule_arm, input_digest
from finreader.audit.checks import check_rules
from finreader.audit.models import Cell, Evidence


def operands(numbers=(80,100,20),start='2025-01-01',end='2025-12-31'):
    facts,cells={},{}
    for key,value in zip(KEYS,numbers):
        cells[key]=Cell(Evidence(key,1,1,key),'income_statement','consolidated',key,2025,end,Decimal(str(value)),1000000,'USD','currency',start)
        facts[key]=dict(fact_id=key,statement='income_statement',canonical_name=key,value=str(cells[key].value),value_status='present',currency='USD',unit='currency',consolidation_scope='consolidated',period_start=start,period_end=end)
    return facts,cells


def is1(facts,cells):
    return next(f for code,_,f in check_rules(facts,cells) if code=='IS1')


@pytest.mark.parametrize('numbers,status',[
    ((80,100,20),'verified'),((110,100,-10),'verified'),((75,100,20),'difference'),
    ((81,100,20),'verified'),((82,100,20),'difference'),((0,0,0),'verified'),
    ((-30,-10,20),'verified'),(('80.02','100.00','20.00'),'difference'),
])
def test_arithmetic_preserved(numbers,status):
    assert is1(*operands(numbers)).status==status


@pytest.mark.parametrize('side', ['facts','cells','both'])
@pytest.mark.parametrize('field,value', [('period_start','2025-10-01'),('period_end','2025-11-30'),('period_start',None),('period_start','FY2025'),('period_start','2026-01-01')])
def test_duration_mismatch_or_unknown_requires_review(side,field,value):
    facts,cells=operands()
    if side in ('facts','both'):facts['net_income'][field]=value
    if side in ('cells','both'):cells['net_income']=replace(cells['net_income'],**{field:value})
    assert is1(facts,cells).status=='review'


def test_non_calendar_fiscal_year_is_supported():
    assert is1(*operands(start='2024-07-28',end='2025-07-26')).status=='verified'


def test_all_unknown_dates_are_not_assumed_annual():
    assert is1(*operands(start=None,end='FY2025')).status=='review'


@pytest.mark.parametrize('field,value', [('currency','CNY'),('scope','parent'),('statement','cash_flow_statement')])
def test_source_context_must_match_reader(field,value):
    facts,cells=operands()
    cells={k:replace(v,**{field:value}) for k,v in cells.items()}
    assert is1(facts,cells).status=='review'


def visible_and_context(numbers=(80,100,20)):
    visible=dict(company='Synthetic fixture',period='FY2025',units='USD million',cells=[
        dict(id='income_statement.'+key,statement='income_statement',period='FY2025',label=key,value=str(v)) for key,v in zip(KEYS,numbers)])
    context=dict(company=visible['company'],period=visible['period'],input_sha256=input_digest(visible),operands={key:dict(
        origin='direct_disclosure_verified',profit_basis='same_operations_and_attribution_verified',
        source_ref='synthetic-fixture:'+key,scope='consolidated',period_start='2025-01-01',period_end='2025-12-31') for key in KEYS})
    return visible,context


@pytest.mark.parametrize('numbers,status', [((80,100,20),'verified'),((75,100,20),'difference')])
def test_verified_context_still_checks_arithmetic(numbers,status):
    visible,context=visible_and_context(numbers)
    output=guarded_rule_arm(visible,context)
    assert next(f for f in output['findings'] if f['rule_id']=='IS1')['status']==status


@pytest.mark.parametrize('field,value', [('origin','derived_operating_plus_interest'),('profit_basis','unknown'),('source_ref',None),('period_start',None)])
def test_insufficient_provenance_is_review_not_clean(field,value):
    visible,context=visible_and_context((75,100,20))
    context['operands']['income_before_tax'][field]=value
    out=guarded_rule_arm(visible,context)
    assert out['result']['verdict']=='review'
    assert not out['rule_coverage']['IS1']


def test_context_binding_and_no_input_mutation():
    visible,context=visible_and_context()
    original=deepcopy((visible,context))
    context['input_sha256']='wrong'
    assert guarded_rule_arm(visible,context)['result']['verdict']=='review'
    context['input_sha256']=original[1]['input_sha256']
    guarded_rule_arm(visible,context)
    assert (visible,context)==original


def test_no_context_cannot_enable_rule():
    visible,_=visible_and_context()
    assert guarded_rule_arm(visible)['result']['verdict']=='review'


def test_duration_mismatch_reported_even_with_derived_pretax():
    visible,context=visible_and_context()
    context['operands']['net_income']['period_start']='2025-10-01'
    context['operands']['income_before_tax']['origin']='derived_operating_plus_interest'
    out=guarded_rule_arm(visible,context)
    assert 'actual_duration_mismatch' in out['is1_applicability']['blockers']
    assert out['result']['verdict']=='review'


def test_other_rule_alarm_survives_is1_rejection():
    visible,context=visible_and_context()
    for key,v in [('total_assets',100),('total_liabilities',80),('total_equity',50)]:
        visible['cells'].append(dict(id='balance_sheet.current_year.'+key,statement='balance_sheet',period='FY2025',label=key,value=str(v)))
    context['input_sha256']=input_digest(visible)
    context['operands']['income_before_tax']['origin']='derived_operating_plus_interest'
    result=guarded_rule_arm(visible,context)['result']
    assert result['verdict']=='difference' and result['rule_ids']==['BS1']
