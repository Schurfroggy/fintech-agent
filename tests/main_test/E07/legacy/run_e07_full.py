"""Freeze, execute and score the twenty offline E07 fault-injection scenarios."""
import csv
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

from run_common import EXP, ROOT, git, hash_file, json_out, jsonl, now, read_rows, tree
from run_n00_full import environment, protected_hashes

CONFIG=EXP/'configs/e07-full-v1.json'
ARMS=('E-S0','E-S1')
RULE_IDS=('BS1','BS2','IS1','CF1','CF2','CROSS1')
FINDING_FIELDS=('status','reason','evidence','original','disclosed','difference')


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def write_csv(path,rows):
    with path.open('x',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)


def optional(path,default):
    try:
        return json.loads(path.read_text()) if path.is_file() else default
    except (OSError,ValueError):
        return default


def normalized_findings(rows,id_key):
    return {r[id_key]:{k:r.get(k) for k in FINDING_FIELDS} for r in rows}


def inspect_scenario(case,arm,raw,elapsed,returncode):
    from finreader.export.json_export import validate_file
    outcome=optional(raw/'outcome.json',{})
    runtime=optional(raw/'runtime.json',{})
    numeric=optional(raw/'numeric_findings.json',{})
    stubs=read_rows(raw/'stub_calls.jsonl') if (raw/'stub_calls.jsonl').is_file() else []
    reader=optional(raw/'reader.json',{})
    expected='completed' if arm=='E-S0' else 'partial'
    schema_errors=validate_file(raw/'reader.json',ROOT/'schemas/reader_output.schema.json') if reader else ['missing_reader']
    facts=[f for s in reader.get('report',{}).get('statements',[]) for f in s['facts']]
    fact_ids={f['fact_id'] for f in facts}
    ff=numeric.get('facts',[])
    rules=numeric.get('rules',[])
    n00=optional(ROOT/case['n00_methods_path'],{})
    n00_findings=n00.get('arms',{}).get('N-A',{}).get('findings',[])
    n00_facts=[f for f in n00_findings if f['kind']=='fact']
    n00_rules=[f for f in n00_findings if f['kind']=='rule']
    source=numeric.get('source',{})
    source_path=Path(source.get('path','__missing__'))
    source_path=source_path if source_path.is_absolute() else raw/source_path
    source_bound=source_path.is_file() and hash_file(source_path)==case['source_metadata']['sha256']==source.get('sha256')
    if case['market']=='US':
        source_bound=source_bound and source.get('accession')==case['accession']
    markdown=(raw/'reader.analysis.md').read_text() if (raw/'reader.analysis.md').is_file() else ''
    markup_ok=bool(markdown) and all(x in markdown for x in [case['reader_run_id'],case['source_metadata']['sha256'],
        '## ReaderResult 复核','## 三表勾稽','## 草稿复核']) and all(f"`{code}`" in markdown for code in RULE_IDS)
    trace_ok=(len(stubs)==3 and [x['phase'] for x in stubs]==['draft','audit','audit']
        and [(x.get('action') or {}).get('op') for x in stubs]==['submit_draft','search','submit_audit']
        and not any(x.get('exception_injected') for x in stubs)) if arm=='E-S0' else (
        len(stubs)==1 and stubs[0].get('phase')=='draft' and stubs[0].get('exception_type')=='ReadTimeout'
        and stubs[0].get('exception_injected') is True and any('ReadTimeout' in n for n in outcome.get('notes',[])))
    complete_numeric=(len(ff)==len(fact_ids)>0 and {f['fact_id'] for f in ff}==fact_ids and
        len(rules)==6 and tuple(r['rule_id'] for r in rules)==RULE_IDS and outcome.get('native_render_capture_count')==1)
    numerical_matches=(normalized_findings(ff,'fact_id')==normalized_findings(n00_facts,'fact_id') and
        normalized_findings(rules,'rule_id')==normalized_findings(n00_rules,'rule_id'))
    zero_external=bool(runtime) and not runtime.get('guard_events') and runtime.get('external_model_calls')==0 and runtime.get('external_network_calls')==0 and all(s.get('external_request') is False for s in stubs)
    checks={'reader_schema_valid':not schema_errors,
        'reader_bytes_preserved':(raw/'reader.json').is_file() and hash_file(raw/'reader.json')==case['reader_sha256'],
        'source_bound':bool(source_bound),'numeric_findings_complete':complete_numeric,
        'numerical_findings_equal_accepted_N00':numerical_matches,
        'native_markdown_present_and_bound':markup_ok,'expected_business_status':outcome.get('audit_status')==expected,
        'within_wall_limit':elapsed<=case['wall_clock_limit_seconds'] and returncode!=124,
        'injection_trace_valid':bool(trace_ok),'zero_external_calls':zero_external}
    return {'expected_business_status':expected,'actual_business_status':outcome.get('audit_status'),
        'execution_status':'completed' if returncode==0 and runtime.get('execution_status')=='completed' else 'failed',
        'checks':checks,'output_retained':all(checks.values()),'schema_errors':schema_errors,
        'facts_count':len(ff),'rules_count':len(rules),'claims_count':len(numeric.get('claims',[])),
        'simulated_transport_calls':len(stubs),'injected_exceptions':sum(s.get('exception_injected',False) for s in stubs),
        'numeric_signature_sha256':outcome.get('numeric_signature_sha256'),'elapsed_seconds':elapsed,
        'error':runtime.get('error'),'returncode':returncode}


def main():
    sys.path.insert(0,str(ROOT/'src'))
    protocol=json.loads(CONFIG.read_text())
    snapshot=tree()
    if snapshot['head']!=protocol['baseline_commit'] or snapshot['branch']!='exp':raise ValueError('Baseline mismatch')
    if git('ls-files','--','local-experiments/'):raise ValueError('Local experiment files are tracked')
    git('check-ignore','-q','--',str(CONFIG.relative_to(ROOT)))
    prior=EXP/'runs'/protocol['input_run']
    acceptance=json.loads((prior/'verification.json').read_text())
    if acceptance['status']!='passed':raise ValueError('N00 source run has not passed machine verification')
    old_cases=read_rows(prior/'cases.jsonl')
    old_predictions=read_rows(prior/'predictions.jsonl')
    assert len(old_cases)==10 and len({c['case_id'] for c in old_cases})==10
    run_id='E07-full-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run=EXP/'runs'/run_id
    run.mkdir()
    for directory in ('inputs','raw','code'):(run/directory).mkdir()
    shutil.copyfile(CONFIG,run/'protocol.json')
    scripts=['run_e07_full.py','e07_full_runtime.py','e07_full_methods.py','n00_full_runtime.py','run_common.py','run_n00_full.py']
    for s in scripts:shutil.copyfile(EXP/'src'/s,run/'code'/s)
    code={str((EXP/'src'/s).relative_to(ROOT)):hash_file(EXP/'src'/s) for s in scripts}
    cases=[]
    for c in old_cases:
        reader_path=prior/'raw'/c['case_id']/'reader.json'
        expected=next(p['reader_sha256'] for p in old_predictions if p['case_id']==c['case_id'] and p['arm_id']=='N-R')
        if hash_file(reader_path)!=expected:raise ValueError('N00 Reader differs from accepted prediction')
        source_meta=json.loads((reader_path.parent/'source.json').read_text())
        for s in c['sources']:
            if hash_file(ROOT/s['path'])!=s['sha256']:raise ValueError('Original source changed since N00')
        reader=json.loads(reader_path.read_text())
        cases.append({'protocol_version':protocol['protocol_version'],'exp_id':'E07','run_id':run_id,
            'case_id':c['case_id'],'market':c['market'],'symbol':c['symbol'],'fiscal_year':c['fiscal_year'],
            'accession':c['accession'],'sources':c['sources'],'source_metadata':source_meta,
            'reader_path':str(reader_path.relative_to(ROOT)),'reader_sha256':expected,'reader_run_id':reader['run_id'],
            'n00_methods_path':str((reader_path.parent/'methods.json').relative_to(ROOT)),
            'n00_methods_sha256':hash_file(reader_path.parent/'methods.json'),
            'scenario_ids':{a:f'{run_id}/{c["case_id"]}/{a}' for a in ARMS},
            'applicable_arms':list(ARMS),'wall_clock_limit_seconds':protocol['wall_clock_limit_seconds_per_scenario']})
    jsonl(run/'cases.jsonl',cases)
    jsonl(run/'requests.jsonl',[])
    protected=protected_hashes()
    manifest={'protocol_version':protocol['protocol_version'],'exp_id':'E07','run_id':run_id,'started_at':now(),
        'protocol_sha256':hash_file(CONFIG),'git_before':snapshot,'code_commit':snapshot['head'],
        'code_sha256':code,'protected_files_before':protected,'input_run':protocol['input_run'],
        'input_acceptance_sha256':hash_file(prior/'verification.json'),'input_manifest_sha256':hash_file(prior/'manifest.json'),
        'user_confirmed_input_run_acceptance':True,'budget':protocol['budget'],'planned_runs':20,
        'environment':{'python':sys.version,'platform':platform.platform(),'machine':platform.machine(),'concurrency':1,
            'packages':{name:metadata.version(name) for name in ('mini-swe-agent','requests','pydantic','pdfplumber','lxml')}},
        'execution_order':[c['scenario_ids'][a] for c in cases for a in ARMS],'commands':[]}
    json_out(run/'manifest.started.json',manifest)
    predictions=[]
    scores=[]
    aborted=None
    for case in cases:
        input_path=run/'inputs'/f"{case['case_id']}.json"
        json_out(input_path,case)
        for arm in ARMS:
            key={k:case[k] for k in ('protocol_version','run_id','exp_id','case_id')}
            key.update(arm_id=arm,attempt=1,scenario_run_id=case['scenario_ids'][arm])
            raw=run/'raw'/case['case_id']/arm
            work=EXP/'work'/run_id/case['case_id']/arm
            if aborted:
                observed={'execution_status':'not_run','actual_business_status':None,
                    'expected_business_status':'completed' if arm=='E-S0' else 'partial',
                    'checks':{},'output_retained':False,'facts_count':0,'rules_count':0,'claims_count':0,
                    'simulated_transport_calls':0,'injected_exceptions':0,'numeric_signature_sha256':None,
                    'elapsed_seconds':0,'error':aborted,'returncode':None}
            else:
                print(f"[{len(predictions)+1}/20] START {case['case_id']} {arm}",flush=True)
                command=[sys.executable,'-B',str(EXP/'src/e07_full_runtime.py'),'--case',str(input_path),'--arm',arm,'--work',str(work)]
                manifest['commands'].append(command)
                start=time.perf_counter()
                try:
                    cp=subprocess.run(command,cwd=run,env=environment(EXP/'work'/run_id/'parent-tmp'),
                                      capture_output=True,text=True,timeout=case['wall_clock_limit_seconds'])
                    log=cp.stdout+cp.stderr
                    rc=cp.returncode
                except subprocess.TimeoutExpired:
                    log='Scenario wall-clock limit exceeded; first attempt preserved; no automatic retry.\n'
                    rc=124
                elapsed=time.perf_counter()-start
                raw.parent.mkdir(parents=True,exist_ok=True)
                if work.exists():shutil.copytree(work,raw)
                else:raw.mkdir()
                (raw/'execution.log').write_text(log)
                observed=inspect_scenario(case,arm,raw,elapsed,rc)
                events=optional(raw/'runtime.json',{}).get('guard_events',[])
                if events:aborted={'reason':'isolation_guard_triggered','scenario':case['scenario_ids'][arm],'events':events}
                print(f"[{len(predictions)+1}/20] DONE {case['case_id']} {arm} status={observed['actual_business_status']} retained={observed['output_retained']}",flush=True)
            row={**key,**observed,'input_sha256':case['reader_sha256'],'external_model_calls':0,'tokens':0,
                'artifacts':str(raw.relative_to(run)) if raw.exists() else None}
            predictions.append(row)
            metric='X4' if arm=='E-S1' else 'control_retention'
            scores.append({**key,'metric_id':metric,'target_id':case['case_id'],'score':int(observed['output_retained']),
                'numerator':int(observed['output_retained']),'denominator':1,'unit':'ratio','status':'scored',
                'checks':observed['checks'],'reason':[k for k,v in observed['checks'].items() if not v] or ([aborted] if observed['execution_status']=='not_run' else []),
                'prediction_ref':f"predictions.jsonl#{case['scenario_ids'][arm]}"})
            # Append checkpoints after every scenario so interrupted attempts remain traceable.
            with (run/'progress.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n')
    jsonl(run/'predictions.jsonl',predictions)
    jsonl(run/'scores.jsonl',scores)
    paired=[]
    for case in cases:
        pair=[p for p in predictions if p['case_id']==case['case_id']]
        same=pair[0]['numeric_signature_sha256'] is not None and pair[0]['numeric_signature_sha256']==pair[1]['numeric_signature_sha256']
        paired.append({'case_id':case['case_id'],'reader_input_identical':pair[0]['input_sha256']==pair[1]['input_sha256'],
                       'numeric_results_identical':same,'normal_status':pair[0]['actual_business_status'],
                       'timeout_status':pair[1]['actual_business_status'],'normal_retained':pair[0]['output_retained'],
                       'timeout_retained':pair[1]['output_retained']})
    write_csv(run/'case_results.csv',paired)
    scenario_rows=[]
    for p in predictions:
        scenario_rows.append({k:p[k] for k in ('case_id','arm_id','scenario_run_id','execution_status',
            'expected_business_status','actual_business_status','output_retained','facts_count','rules_count','claims_count',
            'simulated_transport_calls','injected_exceptions','elapsed_seconds','external_model_calls','tokens')})
    write_csv(run/'scenario_results.csv',scenario_rows)
    summary=[]
    arms={}
    for arm in ARMS:
        pp=[p for p in predictions if p['arm_id']==arm]
        retained=sum(p['output_retained'] for p in pp)
        complete=sum(p['execution_status']=='completed' for p in pp)
        arms[arm]={'planned':10,'completed_scenarios':complete,'retained_outputs':retained,'denominator':10,
            'retention_rate':retained/10,'business_status_counts':dict(Counter(p['actual_business_status'] for p in pp)),
            'simulated_transport_calls':sum(p['simulated_transport_calls'] for p in pp),
            'injected_exceptions':sum(p['injected_exceptions'] for p in pp),
            'facts_saved':sum(p['facts_count'] for p in pp),'rules_saved':sum(p['rules_count'] for p in pp),
            'claims_saved':sum(p['claims_count'] for p in pp)}
        summary.append({'protocol_version':protocol['protocol_version'],'run_id':run_id,'exp_id':'E07','arm_id':arm,
            'stratum':'all','metric_id':'X4' if arm=='E-S1' else 'control_retention','n_planned':10,
            'n_attempted':sum(p['execution_status']!='not_run' for p in pp),'n_completed':complete,
            'n_pending':0,'n_failed':10-complete,'numerator':retained,'denominator':10,'value':retained/10,'unit':'ratio'})
    write_csv(run/'summary.csv',summary)
    after=protected_hashes()
    git_after=tree()
    result={'run_id':run_id,'experiment':'E07','input_run':protocol['input_run'],'cases':10,'planned_scenarios':20,
        'completed_scenarios':sum(p['execution_status']=='completed' for p in predictions),'arms':arms,
        'paired_numeric_identical':sum(p['numeric_results_identical'] for p in paired),'pair_denominator':10,
        'external_model_calls':0,'external_network_calls':0,'tokens':0,'aborted':aborted,
        'protected_files_preserved':protected==after,'git_state_preserved':snapshot==git_after,
        'limitations':'Deterministic post-export drafting ReadTimeout injection only; not real provider reliability or audit correctness.'}
    json_out(run/'experiment_results.json',result)
    manifest.update(ended_at=now(),git_after=git_after,protected_files_after=after,
        protected_files_preserved=protected==after,git_state_preserved=snapshot==git_after,
        completed_scenarios=result['completed_scenarios'],external_model_calls=0,tokens=0,aborted=aborted,
        outputs_sha256={name:hash_file(run/name) for name in ['cases.jsonl','predictions.jsonl','scores.jsonl','summary.csv','case_results.csv','scenario_results.csv','experiment_results.json']})
    json_out(run/'manifest.json',manifest)
    if not result['protected_files_preserved'] or not result['git_state_preserved']:raise RuntimeError('Original tree changed')
    print('RUN_DIR='+str(run),flush=True)
    print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
