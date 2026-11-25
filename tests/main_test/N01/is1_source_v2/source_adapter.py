"""Recover auditable operands from retained source evidence, not benchmark values."""
import re
import sys
from datetime import date
from decimal import Decimal as D
from source_inventory import HERE,ROOT,read,sha
from source_policy import ROWS,BRIDGES,PRETAX_CONCEPTS,SOURCE_FISCAL_LABELS

sys.path.insert(0,str(ROOT/'src'))
from finreader.audit.checks import check_rules, _income_rule_context
from finreader.audit.models import Cell,Evidence


def source_lines(text):
    return {int(m[1]):m[2] for m in re.finditer(r'^L(\d+): ?(.*)$',text,re.M)}


def table_row(text):
    """Parse displayed cells; neither sums operands nor infers a residual."""
    parts=[re.sub(r'【[^】]*】','',p).strip().replace('\u00a0',' ') for p in text.split('|')]
    values=[];label=''
    for i,p in enumerate(parts):
        p=p.strip().replace('$','').strip()
        if p.startswith('(') and not p.endswith(')') and i+1<len(parts) and parts[i+1]==')':p+=')'
        if p in {'—','–','-'}:values.append(D(0));continue
        if re.fullmatch(r'\(?[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\)?',p):
            negative=p.startswith('(')
            values.append(D(p.strip('()').replace(',',''))*(-1 if negative else 1))
        elif p and not label and not values and p not in {')','%'}:
            label=p
    return label,values


def raw_fact(raw,concept,inventory):
    entries=raw['facts']['us-gaap'].get(concept,{}).get('units',{}).get('USD',[])
    selected=[(i,f) for i,f in enumerate(entries) if
        (f.get('accn'),f.get('start'),f.get('end'),f.get('form'))==
        (inventory['accession'],inventory['start'],inventory['end'],'10-K')]
    values={D(str(f['val']))/1000000 for _,f in selected}
    if len(values)>1:raise ValueError('conflicting raw facts: '+concept)
    if not values:return None
    i,f=selected[0]
    return dict(concept=concept,value_million=str(next(iter(values))),
        pointer=f'/facts/us-gaap/{concept}/units/USD/{i}',fact=f)


def recover_source(inventory):
    ticker=inventory['ticker'];path=HERE/'web'/f'{ticker}-statement.txt'
    raw_path=ROOT/inventory['raw_path'];assert sha(raw_path)==inventory['raw_sha256']
    raw=read(raw_path);lines=source_lines(path.read_text())
    assert inventory['filing_url'] in path.read_text()
    before,tax,after,column,net_concept=ROWS[ticker]
    specs=[('income_before_tax',before,1),('income_tax_expense',tax,-1),('net_income',after,None)]
    specs.extend(BRIDGES.get(ticker,[]))
    allowed={s[1] for s in specs}
    blockers=[]
    # Inspect every disclosed row between the selected subtotals. Unmodeled
    # posttax adjustments must not disappear merely because a tag was selected.
    for ln in range(before,after+1):
        if ln not in lines:
            blockers.append('source_excerpt_gap:'+str(ln));continue
        label,nums=table_row(lines[ln])
        if nums and label and ln not in allowed:blockers.append('unmodeled_statement_row:'+str(ln))
    tax_fact=raw_fact(raw,'IncomeTaxExpenseBenefit',inventory)
    net_fact=raw_fact(raw,net_concept,inventory)
    if tax_fact is None or net_fact is None:blockers.append('annual_tax_or_posttax_raw_context_missing')
    pretax=None
    for concept in PRETAX_CONCEPTS:
        candidate=raw_fact(raw,concept,inventory)
        if candidate is not None:
            pretax=candidate;break
    provenance_by_key={'income_tax_expense':tax_fact,'net_income':net_fact,'income_before_tax':pretax}
    operands={}
    for key,ln,coefficient in specs:
        label,amounts=table_row(lines[ln])
        if len(amounts)<=column:raise ValueError(f'{ticker}: missing source amount column {ln}')
        value=amounts[column];display=value;sign=1;raw_support=provenance_by_key.get(key)
        if key=='income_tax_expense' and raw_support:
            raw_value=D(raw_support['value_million'])
            if abs(value-raw_value)<=D('.5'):pass
            elif abs(-value-raw_value)<=D('.5'):
                sign=-1;value=-value
            else:blockers.append('tax_amount_conflicts_with_original_xbrl')
        elif raw_support and abs(value-D(raw_support['value_million']))>D('.5'):
            blockers.append('amount_conflicts_with_original_xbrl:'+key)
        operands[key]=dict(label=label,value_million=str(value),displayed_million=str(display),
            display_to_canonical_sign=sign,coefficient=coefficient,source_line=ln,
            source_text=lines[ln],amount_column=column,raw_support=raw_support,
            evidence_kind='official_10k_table_and_exact_accession_xbrl' if raw_support else 'official_10k_table_direct_disclosure',
            period_start=inventory['start'],period_end=inventory['end'],currency='USD',unit='currency',
            scope='source_face_statement_posttax_subtotal',statement='income_statement',resolution_million='1')
    days=(date.fromisoformat(inventory['end'])-date.fromisoformat(inventory['start'])).days+1
    if not 300<=days<=400:blockers.append('not_an_annual_duration')
    return dict(ticker=ticker,company=inventory['company'],cik=inventory['cik'],accession=inventory['accession'],
        source_fiscal_label=SOURCE_FISCAL_LABELS.get(ticker,inventory['period']),legacy_benchmark_fiscal_label=inventory['period'],
        period_start=inventory['start'],period_end=inventory['end'],filing_url=inventory['filing_url'],index_url=inventory['index_url'],
        source_excerpt=str(path.relative_to(ROOT)),source_excerpt_sha256=sha(path),raw_path=inventory['raw_path'],raw_sha256=sha(raw_path),
        relation_id='IS1-BRIDGE' if ticker in BRIDGES else 'IS1',operands=operands,blockers=blockers,
        note='Source face-statement posttax subtotal, before subsequent NCI/discontinued adjustments; not automatically the benchmark net_income field.')


def make_input(source):
    return dict(ticker=source['ticker'],relation_id=source['relation_id'],
        source_excerpt_sha256=source['source_excerpt_sha256'],
        operands={key:{k:op[k] for k in ('value_million','period_start','period_end','currency','unit','scope','statement')}
                  for key,op in source['operands'].items()})


def evaluate(source,submitted):
    """The evaluator accepts no test labels, perturbation metadata or targets."""
    if source['blockers']:return dict(status='review',reason='; '.join(source['blockers']))
    if (source['ticker'],source['relation_id'],source['source_excerpt_sha256']) != (
        submitted.get('ticker'),submitted.get('relation_id'),submitted.get('source_excerpt_sha256')):
        return dict(status='review',reason='source_binding_mismatch')
    if set(source['operands'])!=set(submitted.get('operands',{})):
        return dict(status='review',reason='missing_or_extra_operand')
    facts,cells={},{}
    for key,source_op in source['operands'].items():
        op=submitted['operands'][key]
        evidence=Evidence(key,1,source_op['source_line'],source_op['source_text'],
            section='Original annual statement',column=source['period_end'],unit_label='USD million')
        cell=Cell(evidence,source_op['statement'],source_op['scope'],source_op['label'],int(source['period_end'][:4]),
            source_op['period_end'],D(source_op['value_million']),1000000,source_op['currency'],source_op['unit'],source_op['period_start'])
        cells[key]=cell
        facts[key]=dict(fact_id=key,canonical_name=key,statement=op['statement'],value=str(D(op['value_million'])*1000000),
            value_status='present',period_start=op['period_start'],period_end=op['period_end'],currency=op['currency'],unit=op['unit'],consolidation_scope=op['scope'])
        if not D(op['value_million']).is_finite():return dict(status='review',reason='non_finite_operand')
    # Three-term rule continues to use the unchanged production calculation.
    if source['relation_id']=='IS1':
        found=next(f for code,_,f in check_rules(facts,cells) if code=='IS1')
        return dict(status=found.status,reason=found.reason,rule_id='IS1',evidence_ids=[e.id for e in found.evidence])
    # Explicitly separate the expanded relation from the original IS1 metric.
    problem=_income_rule_context(list(facts.values()),list(cells.values()))
    if problem:return dict(status='review',reason=problem,rule_id='IS1-BRIDGE')
    def residual(values):
        return values['net_income']-sum(values[k]*D(op['coefficient']) for k,op in source['operands'].items() if k!='net_income')
    reader=residual({k:D(f['value']) for k,f in facts.items()})
    original=residual({k:c.value for k,c in cells.items()})
    tolerance=sum(c.resolution for c in cells.values())/2
    return dict(status='difference' if max(abs(reader),abs(original))>tolerance else 'verified',
        rule_id='IS1-BRIDGE',reason=f'抽取值差额 {reader}，原件差额 {original}，披露精度容差 {tolerance}',
        reader_residual=str(reader),source_residual=str(original),tolerance=str(tolerance),evidence_ids=list(cells))
