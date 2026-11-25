"""Run a new isolated source validation; no old score writes or API calls."""
import csv
import json
from collections import Counter,defaultdict
from datetime import datetime,timezone
from source_inventory import HERE,ROOT,read,write,sha
from source_adapter import evaluate

def verify_preserved():
    before=read(HERE/'before-sha256.json')
    changed=[p for p,h in before.items() if not (ROOT/p).is_file() or sha(ROOT/p)!=h]
    if changed:raise RuntimeError('Protected files changed: '+repr(changed))
    return dict(files_checked=len(before),unchanged=len(before),changed=[])

def main():
    integrity=verify_preserved();freeze=HERE/'freeze';manifest=read(freeze/'manifest.json')
    for group in ['code_sha256','data_sha256','source_excerpt_sha256','source_raw_sha256']:
        for p,h in manifest[group].items():assert sha(ROOT/p)==h,p
    run=HERE/'runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');run.mkdir(parents=True,exist_ok=False)
    sources={s['ticker']:s for s in read(freeze/'sources.json')}
    index=read(freeze/'cases.json');predictions=[]
    # No answer-key access until all predictions have been produced and saved.
    for case in index:
        inp=ROOT/case['input_path'];assert sha(inp)==case['input_sha256']
        prediction=evaluate(sources[case['ticker']],read(inp))
        predictions.append(dict(case_id=case['case_id'],ticker=case['ticker'],relation_id=case['relation_id'],**prediction))
    with (run/'predictions.jsonl').open('x') as f:
        for r in predictions:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    references={r['case_id']:r for r in read(freeze/'references.json')}
    metrics=defaultdict(Counter);scores=[]
    for pred in predictions:
        ref=references[pred['case_id']];kind=ref['kind']
        group='single_operand_errors' if kind.startswith('single-') else kind
        for name in [group,pred['relation_id']+'/'+group]:
            metrics[name]['n']+=1;metrics[name][pred['status']]+=1
            metrics[name]['expected_behavior']+=pred['status']==ref['expected_status']
        scores.append({**pred,'kind':group,'expected_status':ref['expected_status'],
            'has_injected_error':ref['has_injected_error'],
            'detected_error':bool(ref['has_injected_error'] and pred['status']=='difference')})
    with (run/'scores.csv').open('x',newline='') as f:
        fields=['case_id','ticker','relation_id','kind','status','expected_status','has_injected_error','detected_error','reason']
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(scores)
    with (run/'source-operands.csv').open('x',newline='') as f:
        fields=['ticker','relation_id','period_start','period_end','source_fiscal_label','legacy_benchmark_fiscal_label','income_before_tax','income_tax_expense','net_income','posttax_adjustments','source_control_status','filing_url']
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        for source in sources.values():
            row={k:source[k] for k in fields if k in source}
            row.update({k:source['operands'][k]['value_million'] for k in ['income_before_tax','income_tax_expense','net_income']})
            row['posttax_adjustments']=json.dumps({k:dict(value=v['value_million'],coefficient=v['coefficient']) for k,v in source['operands'].items() if k.startswith('posttax_')})
            row['source_control_status']=next(p['status'] for p in predictions if p['case_id']==source['ticker']+'-source-control')
            writer.writerow(row)
    summary=dict(kind='post_hoc_source_reconstruction_functional_validation',company_count=len(sources),case_count=len(predictions),
        groups=dict(metrics),preservation=verify_preserved(),model_calls=0,tokens=0,E01_started=False,
        warnings=['Not comparable to the original FinVerBench F1; inputs and test cases are newly constructed.',
        'Manual source row review is not an automated end-to-end reader or independent double annotation.',
        'Compensated challenges remain known missed errors; do not count expected abstention/limitations as detection successes.'])
    write(run/'summary.json',summary)
    write(run/'manifest.json',dict(input_freeze_sha256=sha(freeze/'manifest.json'),runner_sha256=sha(HERE/'run_validation.py'),
        source_adapter_sha256=sha(HERE/'source_adapter.py'),production_checks_sha256=sha(ROOT/'src/finreader/audit/checks.py')))
    print(json.dumps(dict(output_directory=str(run),**summary),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
