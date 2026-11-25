"""Offline semantic and regression checks against frozen primary-source evidence."""
from copy import deepcopy
from decimal import Decimal as D
import pytest
from source_adapter import table_row,raw_fact,make_input,evaluate
from source_inventory import HERE,read

SOURCES={s['ticker']:s for s in read(HERE/'freeze/sources.json')}

@pytest.mark.parametrize('row,values',[
 ('Tax | (266) | 28 | —',[-266,28,0]),
 ('Profit | $ | 1,234 | $ | (567 | )',[1234,-567]),
 ('Tax | 【66†15】 | 11,504 | 13,810',[11504,13810]),
 ('Profit | $26,804 | 14,066',[26804,14066]),
])
def test_source_table_numeric_parsing(row,values):
    assert table_row(row)[1]==list(map(D,values))


def test_xbrl_selection_uses_exact_accession_and_duration():
    f=dict(accn='a',start='2025-01-01',end='2025-12-31',form='10-K',val=80000000)
    raw={'facts':{'us-gaap':{'NetIncomeLoss':{'units':{'USD':[
        f,{**f,'start':'2025-10-01','val':20000000},{**f,'accn':'other','val':90000000}]}}}}}
    inv=dict(accession='a',start='2025-01-01',end='2025-12-31')
    assert raw_fact(raw,'NetIncomeLoss',inv)['value_million']=='80'
    raw['facts']['us-gaap']['NetIncomeLoss']['units']['USD'].append({**f,'val':81000000})
    with pytest.raises(ValueError,match='conflicting'):raw_fact(raw,'NetIncomeLoss',inv)


@pytest.mark.parametrize('ticker', ['CSCO','GOOGL','INTC','HON','PFE'])
def test_verified_source_operands_remain_detectable(ticker):
    source=SOURCES[ticker];submitted=make_input(source)
    assert evaluate(source,submitted)['status']=='verified'
    for key in ['net_income','income_before_tax','income_tax_expense']:
        changed=deepcopy(submitted)
        changed['operands'][key]['value_million']=str(D(changed['operands'][key]['value_million'])+100)
        assert evaluate(source,changed)['status']=='difference'


def test_honeywell_uses_continuing_including_nci_annual_subtotal():
    source=SOURCES['HON'];net=source['operands']['net_income']
    assert net['raw_support']['concept']=='IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest'
    assert net['period_start']=='2025-01-01' and net['period_end']=='2025-12-31'
    assert net['source_line']==1781


def test_intel_uses_consolidated_profit_not_parent_loss():
    assert SOURCES['INTC']['operands']['net_income']['raw_support']['concept']=='ProfitLoss'


def test_tax_sign_is_xbrl_semantics_not_absolute_value():
    for ticker in ['DIS','PFE']:
        tax=SOURCES[ticker]['operands']['income_tax_expense']
        assert D(tax['value_million'])<0
        assert D(tax['value_million'])==D(tax['raw_support']['value_million'])
    assert SOURCES['DIS']['operands']['income_tax_expense']['display_to_canonical_sign']==-1
    assert SOURCES['PFE']['operands']['income_tax_expense']['display_to_canonical_sign']==1


@pytest.mark.parametrize('ticker', ['AMZN','PM','TMO'])
def test_posttax_adjustment_is_explicit_separate_rule(ticker):
    source=SOURCES[ticker]
    assert source['relation_id']=='IS1-BRIDGE'
    assert evaluate(source,make_input(source))['status']=='verified'
    extra=next(k for k in source['operands'] if k.startswith('posttax_'))
    changed=make_input(source);changed['operands'][extra]['value_million']=str(D(changed['operands'][extra]['value_million'])+100)
    assert evaluate(source,changed)['status']=='difference'
    del changed['operands'][extra]
    assert evaluate(source,changed)['status']=='review'


@pytest.mark.parametrize('ticker', ['CSCO','AMZN'])
@pytest.mark.parametrize('field,value', [('period_start','2025-10-01'),('scope','parent'),('currency','EUR'),('period_start',None)])
def test_context_checks_remain_active(ticker,field,value):
    source=SOURCES[ticker];changed=make_input(source)
    changed['operands']['net_income'][field]=value
    assert evaluate(source,changed)['status']=='review'


def test_source_binding_and_compensating_error_limit():
    source=SOURCES['CSCO'];submitted=make_input(source)
    submitted['source_excerpt_sha256']='wrong'
    assert evaluate(source,submitted)['status']=='review'
    submitted=make_input(source)
    for k in ['net_income','income_before_tax']:
        submitted['operands'][k]['value_million']=str(D(submitted['operands'][k]['value_million'])+100)
    # Deliberately document a limitation; do not label these as detected faults.
    assert evaluate(source,submitted)['status']=='verified'


def test_no_input_or_source_mutation():
    source=deepcopy(SOURCES['CSCO']);submitted=make_input(source);original=deepcopy((source,submitted))
    evaluate(source,submitted)
    assert (source,submitted)==original
