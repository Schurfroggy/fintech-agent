"""Post-hoc offline repair validation. New output directory on every invocation.

Runs all 60 frozen cases, without dropping cases or reading labels in inference.
No model requests and no mutation of old data, predictions, or execution state.
"""
import csv
import hashlib
import importlib.util
import json
import platform
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from guarded_adapter import ROOT, KEYS, guarded_rule_arm, input_digest
import n01_methods

HERE = Path(__file__).resolve().parent
RUN = ROOT/'local-experiments/runs/compact-v4/N01/N01-compact-v4-20261124T162328385361Z'
UP = ROOT/'local-experiments/full-datasets/finverbench/8aef2f48befdab5c57cc383a521711fe11c2df98'


def read(p):
    return json.loads(p.read_text())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write(p,obj):
    with p.open('x') as f: json.dump(obj,f,ensure_ascii=False,indent=2)


def verify_preserved():
    before=read(HERE/'before-sha256.json')
    changed=[p for p,h in before.items() if not (ROOT/p).is_file() or sha(ROOT/p)!=h]
    assert changed==['src/finreader/audit/checks.py'],changed
    return dict(files_checked=len(before),unchanged=len(before)-1,authorized_source_changes=changed)


def context_for(visible,processed,converter):
    p,parsed=processed[visible['company']]
    context=dict(company=visible['company'],period=visible['period'],input_sha256=input_digest(visible),
        processed_file=str(p.relative_to(ROOT)),processed_sha256=sha(p),
        converter_file=str(converter.relative_to(ROOT)),converter_sha256=sha(converter),operands={})
    labels={'net_income':'Net Income (Loss)','income_tax_expense':'Income Tax Expense','income_before_tax':'Operating Income (Loss)'}
    for key,label in labels.items():
        entry=parsed['income_statement']['line_items'].get(label,{}).get('periods',{}).get(visible['period'],{})
        context['operands'][key]=dict(
            origin='derived_operating_plus_interest' if key=='income_before_tax' else 'parsed_xbrl_unverified_basis',
            period_start=entry.get('start'),period_end=entry.get('end'),scope='company_statement',
            profit_basis='unknown',source_ref=f"{p.relative_to(ROOT)}#/income_statement/line_items/{label}/periods/{visible['period']}")
    return context


def counts(records,refs):
    counts=Counter()
    for r in records:
        error=refs[r['case_id']]['has_error'];verdict=r['output']['result']['verdict']
        counts['n_error' if error else 'n_clean']+=1
        counts['TP' if error and verdict=='difference' else 'FN' if error else
               'FP' if verdict=='difference' else 'TN' if verdict=='no_difference' else 'U_clean']+=1
        counts['resolved' if verdict!='review' else 'review']+=1
        is1=next(f for f in r['output']['findings'] if f['rule_id']=='IS1')
        counts['IS1_'+is1['status']]+=1
    for key in ['TP','FP','FN','TN','U_clean','resolved','review','IS1_review','IS1_verified','IS1_difference']: counts.setdefault(key,0)
    den=2*counts['TP']+counts['FP']+counts['FN']
    return {**counts,'f1':2*counts['TP']/den if den else None,
        'fpr':None if counts['U_clean'] else counts['FP']/counts['n_clean'],
        'fpr_identification_bounds':[counts['FP']/counts['n_clean'],(counts['FP']+counts['U_clean'])/counts['n_clean']],
        'decision_coverage':counts['resolved']/len(records)}


def main():
    integrity=verify_preserved()
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    out=HERE/'runs'/stamp
    out.mkdir(parents=True,exist_ok=False)
    converter=UP/'src/data/convert_to_benchmark_format.py'
    # This provenance policy applies to the pinned converter, not arbitrary datasets.
    assert sha(converter)==read(HERE/'before-sha256.json')[str(converter.relative_to(ROOT))]
    processed={read(p)['metadata']['entity_name']:(p,read(p)) for p in (UP/'data/processed').glob('*.json')}
    spec=importlib.util.spec_from_file_location('finreader.audit._repair_baseline',HERE/'checks.before.py')
    baseline=importlib.util.module_from_spec(spec);spec.loader.exec_module(baseline)
    cases=[json.loads(s) for s in (RUN/'cases.jsonl').read_text().splitlines()]
    manifest=dict(kind='post_hoc_repair_validation_not_confirmatory_experiment',sample_count=len(cases),
        source_run=str(RUN.relative_to(ROOT)),python=sys.version,platform=platform.platform(),
        model_requests=0,tokens=0,E01_started=False,
        inference_uses_labels=False,scope='all 60 frozen cases, N-E only; external provenance guard is a new condition',
        code_sha256={str(p.relative_to(ROOT)):sha(p) for p in [HERE/'guarded_adapter.py',HERE/'validate.py',HERE/'test_repair.py',HERE/'checks.before.py',ROOT/'src/finreader/audit/checks.py',ROOT/'local-experiments/src/n01_methods.py']})
    write(out/'manifest.json',manifest)
    prior,new=[],[]
    for case in cases:
        cid=case['case_id'];visible=read(ROOT/case['visible_path'])
        assert sha(ROOT/case['visible_path'])==case['visible_sha256']
        saved=read(RUN/'raw'/cid/'N-E/rule-output.json')
        current=n01_methods.check_rules
        try:
            n01_methods.check_rules=baseline.check_rules
            assert n01_methods.rule_arm(visible)==saved
        finally:
            n01_methods.check_rules=current
        context=context_for(visible,processed,converter)
        fixed=guarded_rule_arm(visible,context)
        assert [f for f in saved['findings'] if f['rule_id']!='IS1']==[f for f in fixed['findings'] if f['rule_id']!='IS1']
        case_dir=out/cid;case_dir.mkdir()
        write(case_dir/'context.json',context);write(case_dir/'rule-output.json',fixed)
        prior.append(dict(case_id=cid,output=saved));new.append(dict(case_id=cid,output=fixed))
    # Only now load labels, for reporting. They never enter context_for/guarded_rule_arm.
    refs={r['case_id']:r for r in map(json.loads,(RUN/'reference/facts.jsonl').read_text().splitlines())}
    summary=dict(baseline=counts(prior,refs),repaired=counts(new,refs),
        baseline_reproduced_cases=len(cases),other_rules_unchanged_cases=len(cases),
        provenance_gate='all IS1 cases lack independently verified direct pretax and compatible profit basis',
        interpretation='More review decisions are abstention, not evidence of improved accuracy. Original results remain authoritative for the original condition.',
        preservation=verify_preserved(),model_requests=0,tokens=0,E01_started=False)
    write(out/'summary.json',summary)
    rows=[]
    for old,fixed in zip(prior,new):
        cid=old['case_id'];a=old['output'];b=fixed['output']
        rows.append(dict(case_id=cid,has_error=refs[cid]['has_error'],old_verdict=a['result']['verdict'],new_verdict=b['result']['verdict'],
            old_IS1=next(f['status'] for f in a['findings'] if f['rule_id']=='IS1'),new_IS1=next(f['status'] for f in b['findings'] if f['rule_id']=='IS1'),
            old_alarm_rules=';'.join(a['result']['rule_ids']),new_alarm_rules=';'.join(b['result']['rule_ids'])))
    with (out/'comparison.csv').open('x',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    print(json.dumps({'output_directory':str(out),**summary},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
