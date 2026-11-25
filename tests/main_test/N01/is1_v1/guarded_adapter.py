"""Versioned experimental adapter; frozen N01 methods and inputs are read-only.

Provenance contains no answer labels or reference amounts. Values always come
from the visible table. Unknown provenance leads to review, never a clean vote.
"""
import hashlib
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'local-experiments/src')]
from finreader.audit.checks import check_rules
from finreader.audit.models import Cell, Evidence
from n01_methods import rule_arm as prior_adapter

KEYS = ('net_income', 'income_before_tax', 'income_tax_expense')


def input_digest(visible):
    return hashlib.sha256(json.dumps(visible, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def guarded_rule_arm(visible, context=None):
    output = prior_adapter(visible)
    rows = {r['id']: r for r in visible['cells']}
    is1 = next(f for f in output['findings'] if f['rule_id']=='IS1')
    blockers = []
    if not context or context.get('input_sha256') != input_digest(visible):
        blockers.append('unbound_or_missing_provenance')
    elif (context.get('company'),context.get('period')) != (visible['company'],visible['period']):
        blockers.append('provenance_identity_mismatch')
    facts, cells = {}, {}
    intervals = set()
    for key in KEYS:
        ident = 'income_statement.'+key
        if ident not in rows:
            blockers.append('missing_operand:'+key)
            continue
        metadata = (context or {}).get('operands',{}).get(key,{})
        if metadata.get('origin') != 'direct_disclosure_verified':
            blockers.append('unverified_or_derived_operand:'+key)
        # These are required provenance assertions, not inferred from field names.
        if metadata.get('profit_basis') != 'same_operations_and_attribution_verified':
            blockers.append('unverified_profit_basis:'+key)
        if not metadata.get('source_ref'):
            blockers.append('missing_source_reference:'+key)
        try:
            start=date.fromisoformat(metadata.get('period_start'))
            end=date.fromisoformat(metadata.get('period_end'))
            if start>end:
                blockers.append('reversed_period:'+key)
            intervals.add((start,end))
        except (TypeError,ValueError):
            blockers.append('missing_or_invalid_actual_period:'+key)
        row = rows[ident]
        number = Decimal(row['value'].replace(',',''))
        scope = metadata.get('scope')
        evidence = Evidence(ident,1,row.get('line_number',row.get('line',1)),f"{row['label']} {row['value']}",unit_label='USD million')
        cell = Cell(evidence,'income_statement',scope,row['label'],int(visible['period'][2:]),
                    metadata.get('period_end'),number,1000000,'USD','currency',metadata.get('period_start'))
        cells[ident] = cell
        facts[ident] = dict(fact_id=ident,statement='income_statement',canonical_name=key,
            value=str(cell.value),value_status='present',currency='USD',unit='currency',
            consolidation_scope=scope,period_start=cell.period_start,period_end=cell.period_end)
    if len(intervals)>1:
        blockers.append('actual_duration_mismatch')
    if blockers:
        is1['status'] = 'review'
        is1['reason'] = 'IS1 适用性未获证据支持：'+'; '.join(blockers)
    else:
        finding = next(f for code,_,f in check_rules(facts,cells) if code=='IS1')
        is1.update(status=finding.status,reason=finding.reason,evidence_ids=[e.id for e in finding.evidence])
    alarms = [f for f in output['findings'] if f['status']=='difference']
    verdict = 'difference' if alarms else ('review' if any(f['status']=='review' for f in output['findings']) else 'no_difference')
    output['result'] = dict(verdict=verdict,affected_targets=[],rule_ids=[f['rule_id'] for f in alarms],
        evidence_ids=list(dict.fromkeys(e for f in alarms for e in f['evidence_ids'])))
    output['rule_coverage'] = {f['rule_id']:f['status']!='review' for f in output['findings']}
    output['is1_applicability'] = dict(blockers=blockers,status=is1['status'])
    return output
