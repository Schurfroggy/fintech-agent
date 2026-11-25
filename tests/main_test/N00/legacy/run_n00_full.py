"""Execute only full N00 and preserve all twenty paired outcomes without model calls."""
import csv
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

from run_common import EXP, ROOT, hash_file, json_out, jsonl, now, tree, git

CONFIG=EXP/'configs/n00-full-v1.json'
REFERENCE=EXP/'manifests/n00-full-v1/reference'
ARMS=('N-R','N-A')


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def environment(tmp):
    tmp.mkdir(parents=True,exist_ok=True)
    env={k:os.environ[k] for k in ('PATH','LANG','LC_ALL','LC_CTYPE','__CF_USER_TEXT_ENCODING') if k in os.environ}
    env.update(TMPDIR=str(tmp),PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(ROOT/'src'),TZ='UTC')
    return env


def protected_hashes():
    paths=[]
    for base in ('src','vendor','schemas','annual-reports-10','tests'):
        paths.extend(p for p in (ROOT/base).rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.name!='.DS_Store')
    return {str(p.relative_to(ROOT)):hash_file(p) for p in sorted(paths)}


def main():
    protocol=json.loads(CONFIG.read_text())
    git_before=tree()
    if git_before['head']!=protocol['baseline_commit'] or git_before['branch']!='exp':
        raise ValueError('Baseline mismatch')
    if git('ls-files','--','local-experiments/'):
        raise ValueError('Experiment directory is tracked')
    git('check-ignore','-q','--',str(CONFIG.relative_to(ROOT)))
    identities=[json.loads(line) for line in (REFERENCE/'identities.jsonl').read_text().splitlines()]
    assert len(identities)==10 and len({i['case_id'] for i in identities})==10
    ref_freeze=json.loads((REFERENCE/'freeze.json').read_text())
    for obj in ref_freeze['files']:
        assert hash_file(REFERENCE/obj['path'])==obj['sha256']
    for item in identities:
        for src in item['sources']:
            assert hash_file(ROOT/src['path'])==src['sha256']
    run_id='N00-full-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run=EXP/'runs'/run_id
    run.mkdir()
    (run/'inputs').mkdir()
    (run/'reference').mkdir()
    (run/'raw').mkdir()
    for p in sorted(REFERENCE.iterdir()):
        if p.is_file():shutil.copyfile(p,run/'reference'/p.name)
    shutil.copyfile(CONFIG,run/'protocol.json')
    protected_before=protected_hashes()
    scripts=['run_n00_full.py','n00_full_runtime.py','n00_full_methods.py','n00_full_reference.py']
    manifest={'protocol_version':protocol['protocol_version'],'exp_id':'N00','run_id':run_id,
        'started_at':now(),'protocol_sha256':hash_file(CONFIG),'parent_protocol_sha256':hash_file(ROOT/'实验测试规约.md'),
        'git_before':git_before,'code_commit':git_before['head'],'model':None,'budget':protocol['budget'],
        'code_sha256':{s:hash_file(EXP/'src'/s) for s in scripts},
        'source_hashes_before':protected_before,'reference_freeze_sha256':hash_file(run/'reference/freeze.json'),
        'environment':{'python':sys.version,'platform':platform.platform(),'machine':platform.machine(),
            'cpu_count':os.cpu_count(),'concurrency':1,'packages':{p:metadata.version(p) for p in ['pdfplumber','pydantic','openpyxl','lxml','langgraph']}},
        'commands':[],'planned_runs':20,'model_calls':0,'tokens':0,'human_review_status':'not_performed'}
    cases=[]
    for i in identities:
        by_role={s['role']:s['path'] for s in i['sources']}
        cases.append({'protocol_version':protocol['protocol_version'],'exp_id':'N00','run_id':run_id,
            'case_id':i['case_id'],'symbol':i['issuer_id'],'market':i['market'],'fiscal_year':i['fiscal_year'],
            'period_end':i['period_end'],'accession':i['accession'],'sources':i['sources'],
            'pdf':by_role.get('pdf'),'html':by_role.get('html'),'xbrl':by_role.get('xbrl'),
            'applicable_arms':list(ARMS),'input_sha256':fingerprint(i['sources'])})
    jsonl(run/'cases.jsonl',cases)
    jsonl(run/'requests.jsonl',[])
    manifest['execution_order']=[c['case_id'] for c in cases]
    json_out(run/'manifest.started.json',manifest)
    preds=[]
    findings=[]
    identities_out=[]
    results=[]
    for n,(case,identity) in enumerate(zip(cases,identities),1):
        print(f"[{n}/10] START {case['case_id']}",flush=True)
        case_path=run/'inputs'/f"{case['case_id']}.json"
        json_out(case_path,case)
        work=EXP/'work'/run_id/case['case_id']
        raw=run/'raw'/case['case_id']
        raw.mkdir()
        cmd=[sys.executable,'-B',str(EXP/'src/n00_full_runtime.py'),'--case',str(case_path),'--work',str(work)]
        manifest['commands'].append(cmd)
        t=time.perf_counter()
        try:
            cp=subprocess.run(cmd,cwd=run,env=environment(EXP/'work'/run_id/'parent-tmp'),
                              capture_output=True,text=True,timeout=protocol['timeout_seconds_per_case'])
            (raw/'execution.log').write_text(cp.stdout+cp.stderr)
            exit_code=cp.returncode
        except subprocess.TimeoutExpired as exc:
            (raw/'execution.log').write_text('Case wall-clock limit exceeded; no automatic retry.\n')
            exit_code=124
        for filename in ['reader.json','methods.json','source.json','runtime.json','vendor_guard.json']:
            if (work/filename).exists():shutil.copyfile(work/filename,raw/filename)
        runtime=json.loads((raw/'runtime.json').read_text()) if (raw/'runtime.json').exists() else {'status':'failed'}
        reader=json.loads((raw/'reader.json').read_text()) if (raw/'reader.json').exists() else None
        methods=json.loads((raw/'methods.json').read_text()) if (raw/'methods.json').exists() else None
        source=json.loads((raw/'source.json').read_text()) if (raw/'source.json').exists() else None
        vendor=json.loads((raw/'vendor_guard.json').read_text()) if (raw/'vendor_guard.json').exists() else {'events':[]}
        guarded_events=runtime.get('network_or_write_guard_events',[])+vendor.get('events',[])
        completed=exit_code==0 and runtime.get('status')=='completed' and methods is not None and not guarded_events
        report=reader.get('report',{}) if reader else {}
        doc=report.get('document',{})
        source_ok=bool(source) and any(s['sha256']==source.get('sha256') for s in case['sources'])
        period_ok=report.get('fiscal_year')==case['fiscal_year'] and doc.get('period_end')==case['period_end']
        issuer_ok=report.get('company_name')==case['symbol'] and doc.get('company_name')==case['symbol']
        accession_ok=case['market']=='CN' or bool(source and source.get('accession')==case['accession'])
        identity_ok=identity['identity_passed'] and source_ok and period_ok and issuer_ok and accession_ok
        checks={'source_identity_reference':identity['identity_passed'],'source_binding':source_ok,
                'reader_period':period_ok,'reader_issuer':issuer_ok,'accession_binding':accession_ok}
        identities_out.append({'case_id':case['case_id'],'metric_id':'QC1','passed':identity_ok,
                               'checks':checks,'review_status':'AI-assisted source verification'})
        for arm in ARMS:
            key={k:case[k] for k in ('protocol_version','run_id','exp_id','case_id')}
            key.update(arm_id=arm,attempt=1)
            output=methods['arms'][arm] if completed else None
            arm_findings=output['findings'] if output else []
            findings.extend({**key,**f} for f in arm_findings)
            preds.append({**key,'status':'completed' if completed else 'failed',
                'input_sha256':case['input_sha256'],'reader_sha256':hash_file(raw/'reader.json') if reader else None,
                'shared_cells_sha256':methods['shared']['shared_cells_sha256'] if methods else None,
                'result':{'findings':len(arm_findings),'status_counts':output['status_counts']} if output else None,
                'raw_output_path':f"raw/{case['case_id']}/methods.json" if methods else None,
                'elapsed_ms':output['elapsed_ms'] if output else None,
                'error_code':None if completed else f'case_exit_{exit_code}',
                'evidence':list(dict.fromkeys(e['id'] for f in arm_findings for e in f['evidence']))})
            rule_counts=Counter(f['status'] for f in arm_findings if f['kind']=='rule')
            fact_counts=Counter(f['status'] for f in arm_findings if f['kind']=='fact')
            results.append({'case_id':case['case_id'],'market':case['market'],'arm_id':arm,
                'execution_status':'completed' if completed else 'failed','identity_passed':identity_ok,
                'reader_facts':methods['shared']['fact_count'] if methods else None,
                'matched_cells':methods['shared']['matched_cell_count'] if methods else None,
                'rules_verified':rule_counts['verified'],'rules_difference':rule_counts['difference'],
                'rules_review':rule_counts['review'],'facts_verified':fact_counts['verified'],
                'facts_difference':fact_counts['difference'],'facts_review':fact_counts['review'],
                'case_elapsed_seconds':round(time.perf_counter()-t,3),'model_calls':0,'tokens':0})
        print(f"[{n}/10] {'DONE' if completed else 'FAILED'} {case['case_id']} QC1={identity_ok} facts={results[-1]['reader_facts']}",flush=True)
        if guarded_events:
            raise RuntimeError('Isolation guard fired; inspect preserved case artifacts before continuing.')
    jsonl(run/'predictions.jsonl',preds)
    jsonl(run/'findings.jsonl',findings)
    jsonl(run/'identity_checks.jsonl',identities_out)
    with (run/'results.csv').open('x',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(results[0]));w.writeheader();w.writerows(results)
    totals={arm:{'completed':sum(r['arm_id']==arm and r['execution_status']=='completed' for r in results),
        **{k:sum(r[k] for r in results if r['arm_id']==arm) for k in ['rules_verified','rules_difference','rules_review','facts_verified','facts_difference','facts_review']}} for arm in ARMS}
    json_out(run/'results.json',{'run_id':run_id,'planned_runs':20,'identity_passed':sum(x['passed'] for x in identities_out),
        'identity_denominator':10,'arms':totals,'model_calls':0,'tokens':0,
        'reference_scoring':'See scores.jsonl/reference_scores.csv when independent scorer completes.',
        'human_review_status':'not_performed','warning':'Finding status counts are not detection accuracy or false-positive rates.'})
    after=protected_hashes()
    manifest.update(ended_at=now(),git_after=tree(),source_hashes_after=after,
        tree_preserved=git_before==tree(),protected_files_preserved=protected_before==after,
        cases_sha256=hash_file(run/'cases.jsonl'),completed_runs=sum(p['status']=='completed' for p in preds))
    json_out(run/'manifest.json',manifest)
    if not manifest['tree_preserved'] or not manifest['protected_files_preserved']:
        raise RuntimeError('Source or Git state changed')
    print('RUN_DIR='+str(run),flush=True)


if __name__=='__main__':
    main()
