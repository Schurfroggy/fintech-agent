"""Independent read-only checks for E07 records and native audit artifact retention."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT=Path(__file__).resolve().parents[2]
EXP=ROOT/'local-experiments'
sys.path.insert(0,str(ROOT/'src'))
ARMS=('E-S0','E-S1')
RULES=('BS1','BS2','IS1','CF1','CF2','CROSS1')
FINDING_KEYS=('status','reason','evidence','original','disclosed','difference')
NUMERIC_KEYS=('facts','rules','claims','disclosures')


def load(path):return json.loads(Path(path).read_text())
def rows(path):return [json.loads(s) for s in Path(path).read_text().splitlines() if s.strip()]
def canonical(obj):return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def fingerprint(obj):return hashlib.sha256(canonical(obj).encode()).hexdigest()


class Checks:
    def __init__(self):self.passed=0;self.failures=[]
    def check(self,condition,name,detail=None):
        if condition:self.passed+=1
        else:self.failures.append({'check':name,'detail':detail})


def current_git():
    def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT)
    return {'head':git('rev-parse','HEAD').decode().strip(),
        'branch':git('branch','--show-current').decode().strip(),
        'status':git('status','--porcelain','--untracked-files=all').decode(),
        'tracked_diff_sha256':hashlib.sha256(git('diff','--no-ext-diff','--binary')).hexdigest(),
        'staged_diff_sha256':hashlib.sha256(git('diff','--cached','--no-ext-diff','--binary')).hexdigest()}


def finding(row):
    from finreader.audit.models import Evidence,Finding
    args={k:row.get(k) for k in FINDING_KEYS}
    args['evidence']=tuple(Evidence(**e) for e in args['evidence'])
    for k in ('original','disclosed','difference'):
        if args[k] is not None:args[k]=Decimal(args[k])
    return Finding(**args)


def source_object(raw,source,market):
    from finreader.filing_source import PdfSource,SecHtmlSource
    source=dict(source)
    source['path']=(raw/source['path']).resolve()
    return (SecHtmlSource if market=='US' else PdfSource)(**source)


def rerender(raw,reader,numeric,market):
    """Reconstruct native dataclasses and render in memory without file writes."""
    from finreader.audit.models import Cell,Claim,Evidence
    from finreader.audit.render import render_analysis
    from finreader.audit.checks import collect_facts
    cells={}
    for key,record in numeric['cells'].items():
        record=dict(record)
        record['printed']=Decimal(record['printed'])
        record['evidence']=Evidence(**record['evidence'])
        cells[key]=Cell(**record)
    claims=[]
    for row in numeric['claims']:
        obj=dict(row['claim'])
        if obj['value'] is not None:obj['value']=Decimal(obj['value'])
        claims.append(Claim(**obj))
    return render_analysis(reader,source_object(raw,numeric['source'],market),raw/'reader.analysis.md',
        facts=collect_facts(reader),cells=cells,claims=claims,
        factual={r['fact_id']:finding(r) for r in numeric['facts']},
        analysis={r['claim_id']:finding(r) for r in numeric['claims']},
        rules=[(r['rule_id'],r['title'],finding(r)) for r in numeric['rules']],
        disclosures={r['disclosure_id']:(r['title'],finding(r)) for r in numeric['disclosures']},
        notes=numeric['notes'])


def native_comparable(row):return {k:row.get(k) for k in FINDING_KEYS}


def validate(run_dir):
    from finreader.export.json_export import validate_file
    from finreader.audit.checks import collect_facts,default_plan,make_claims
    run=Path(run_dir).resolve()
    if not run.is_relative_to(EXP/'runs'):raise ValueError('Expected isolated E07 run directory')
    ck=Checks()
    manifest=load(run/'manifest.json')
    protocol=load(run/'protocol.json')
    cases=rows(run/'cases.jsonl')
    predictions=rows(run/'predictions.jsonl')
    cid_list=[c['case_id'] for c in cases]
    pairs={(cid,arm) for cid in cid_list for arm in ARMS}
    ck.check(len(cases)==len(set(cid_list))==10,'ten_unique_frozen_cases')
    ck.check(len(predictions)==20 and {(p['case_id'],p['arm_id']) for p in predictions}==pairs,'twenty_unique_scenario_positions')
    ck.check(manifest['run_id']==run.name and manifest['exp_id']=='E07','run_identity')
    ck.check(protocol['protocol_version']==manifest['protocol_version'],'protocol_version')
    ck.check(sha(run/'protocol.json')==manifest['protocol_sha256'],'protocol_fingerprint')
    ck.check(protocol['input_run']=='N00-full-20261124T124312360135Z','accepted_n00_input_run')
    n00=EXP/'runs'/protocol['input_run']
    n00_receipt=load(n00/'verification.json')
    ck.check(n00_receipt['status']=='passed' and n00_receipt['checks_failed']==0,'n00_independent_acceptance')
    ck.check(n00_receipt['manifest_sha256']==sha(n00/'manifest.json'),'n00_manifest_still_frozen')
    ck.check((run/'requests.jsonl').stat().st_size==0,'zero_real_request_ledger')
    ck.check(protocol['budget']=={'external_model_calls':0,'external_network_calls':0,'tokens':0},'zero_external_budget')
    ck.check(manifest['git_before']==manifest['git_after']==current_git(),'git_state_preserved')
    ck.check(manifest.get('git_state_preserved') is True,'git_preservation_flag')
    before=manifest['protected_files_before']
    after=manifest['protected_files_after']
    ck.check(bool(before) and before==after,'protected_sources_preserved')
    for path,expected in before.items():
        ck.check((ROOT/path).is_file() and sha(ROOT/path)==expected,'protected_source_hash',path)
    for path,expected in manifest['code_sha256'].items():
        p=ROOT/path if '/' in path else EXP/'src'/path
        ck.check(p.is_file() and sha(p)==expected,'execution_code_fingerprint',path)
        ck.check(sha(run/'code'/p.name)==expected,'archived_execution_code_fingerprint',path)
    ck.check(manifest['input_acceptance_sha256']==sha(n00/'verification.json'),'input_acceptance_receipt_hash')
    ck.check(manifest['input_manifest_sha256']==sha(n00/'manifest.json'),'input_manifest_hash')
    ck.check(manifest['external_model_calls']==manifest['tokens']==0,'zero_manifest_model_usage')
    for path,expected in manifest['outputs_sha256'].items():
        ck.check(sha(run/path)==expected,'output_fingerprint',path)
    if 'cases_sha256' in manifest:ck.check(sha(run/'cases.jsonl')==manifest['cases_sha256'],'cases_fingerprint')
    observations={'business_failures':[],'case_components':{},'X4':{'numerator':0,'denominator':10},
                  'control_retention':{'numerator':0,'denominator':10},'paired_numeric_equal':0,
                  'native_markdown_recomputed':0,'simulated_transport_calls':0,
                  'external_model_calls':0,'external_network_calls':0,'tokens':0}
    scores=rows(run/'scores.jsonl')
    ck.check(len(scores)==20 and {(s['case_id'],s['arm_id']) for s in scores}==pairs,'twenty_score_positions')
    ck.check(rows(run/'progress.jsonl')==predictions,'incremental_progress_matches_final_predictions')
    expected_case_results=[]
    expected_scenario_results=[]
    n00_cases={c['case_id']:c for c in rows(n00/'cases.jsonl')}
    ck.check(set(n00_cases)==set(cid_list),'same_ten_cases_as_accepted_n00')
    for case in cases:
        cid=case['case_id']
        ck.check(case['reader_sha256']==sha(ROOT/case['reader_path'])==sha(n00/'raw'/cid/'reader.json'),'accepted_reader_input_hash',cid)
        ck.check(case['sources']==n00_cases[cid]['sources'],'same_originals_as_n00',cid)
        ck.check(sha(ROOT/case['n00_methods_path'])==case['n00_methods_sha256'],'accepted_n00_findings_fingerprint',cid)
        ck.check(load(run/'inputs'/f'{cid}.json')==case,'worker_input_equals_frozen_case',cid)
        for original in case['sources']:
            ck.check(sha(ROOT/original['path'])==original['sha256'],'original_source_fingerprint',original['path'])
        numeric_by_arm={}
        reader_hashes=[]
        n00_methods=load(n00/'raw'/cid/'methods.json')
        for arm in ARMS:
            raw=run/'raw'/cid/arm
            key=(cid,arm)
            pred=next(p for p in predictions if (p['case_id'],p['arm_id'])==key)
            required=['reader.json','reader.analysis.md','numeric_findings.json','stub_calls.jsonl','outcome.json','runtime.json']
            present={name:(raw/name).is_file() for name in required}
            if not all(present.values()):
                observations['business_failures'].append({'case_id':cid,'arm_id':arm,'missing_artifacts':[p for p,v in present.items() if not v]})
                ck.check(pred.get('status',pred.get('execution_status')) not in {'completed','success'},'missing_artifact_failure_recorded',key)
                observations['case_components'][cid+'/'+arm]={'retained':False}
                continue
            runtime=load(raw/'runtime.json')
            outcome=load(raw/'outcome.json')
            numeric=load(raw/'numeric_findings.json')
            reader=load(raw/'reader.json')
            calls=rows(raw/'stub_calls.jsonl')
            report=(raw/'reader.analysis.md').read_text()
            schema_errors=validate_file(raw/'reader.json',ROOT/'schemas/reader_output.schema.json')
            reader_sha=sha(raw/'reader.json')
            reader_hashes.append(reader_sha)
            facts=collect_facts(reader)
            expected_status='completed' if arm=='E-S0' else 'partial'
            ck.check(runtime['scenario_run_id']==case['scenario_ids'][arm],'scenario_identifier',key)
            ck.check(runtime['case_id']==cid and runtime['arm_id']==arm,'runtime_case_binding',key)
            ck.check(pred['scenario_run_id']==case['scenario_ids'][arm] and pred['input_sha256']==case['reader_sha256'],'prediction_scenario_and_input_binding',key)
            ck.check(pred['attempt']==1 and pred['external_model_calls']==pred['tokens']==0,'first_attempt_without_model',key)
            ck.check(not runtime['guard_events'],'no_network_write_or_credential_guard_events',key)
            ck.check(all(runtime[k]==0 for k in ('external_network_calls','external_model_calls','tokens')),'zero_runtime_external_usage',key)
            ck.check(outcome['model_calls']==outcome['tokens']==0,'zero_method_external_usage',key)
            ck.check(reader['run_id']==outcome['reader_run_id']==numeric['reader_run_id'],'reader_run_id_preserved',key)
            ck.check(reader['run_id']==load(n00/'raw'/cid/'reader.json')['run_id'],'n00_reader_run_id_binding',key)
            ck.check(outcome['reader_before_sha256']==outcome['reader_after_sha256']==reader_sha,'reader_hash_receipt',key)
            ck.check(outcome['reader_unchanged']==(reader_sha==case['reader_sha256']),'reader_unchanged_flag_recomputed',key)
            source_path=(raw/numeric['source']['path']).resolve()
            source_present=source_path.is_relative_to(raw) and source_path.is_file()
            source_sha=sha(source_path) if source_present else None
            expected_source=next(s for s in case['sources'] if s['role']==('html' if case['market']=='US' else 'pdf'))
            source_bound=source_present and source_sha==numeric['source']['sha256']==expected_source['sha256']
            ck.check(source_bound,'native_report_source_snapshot_bound',key)
            ck.check(outcome['source_before_sha256']==outcome['source_after_sha256']==expected_source['sha256'],'source_unchanged_receipt',key)
            if case['market']=='US':
                ck.check(numeric['source']['accession']==case['accession'],'sec_accession_binding',key)
            ck.check(outcome['native_render_capture_count']==1,'single_native_render',key)
            complete_numeric=(len(numeric['facts'])==len(facts) and {f['fact_id'] for f in numeric['facts']}==set(facts)
                and tuple(f['rule_id'] for f in numeric['rules'])==RULES)
            ck.check(complete_numeric,'all_facts_and_six_rule_positions_present',key)
            for kind in NUMERIC_KEYS:
                ck.check(outcome[kind+'_count']==len(numeric[kind]),'finding_count_recomputed',[*key,kind])
                ck.check(outcome['status_counts'][kind]==dict(Counter(f['status'] for f in numeric[kind])),'finding_status_counts_recomputed',[*key,kind])
            ck.check(outcome['numeric_signature_sha256']==fingerprint({k:numeric[k] for k in NUMERIC_KEYS}),'numeric_signature_recomputed',key)
            ck.check(outcome['notes']==numeric['notes'],'native_notes_preserved',key)
            flat=[f for k in NUMERIC_KEYS for f in numeric[k]]
            for status,name in [('difference','native_difference_count'),('review','native_review_count')]:
                ck.check(outcome[name]==sum(f['status']==status for f in flat),'native_outcome_finding_counts',[*key,name])
            n00_facts={f['fact_id']:native_comparable(f) for f in n00_methods['arms']['N-A']['findings'] if f['kind']=='fact'}
            n00_rules={f['rule_id']:native_comparable(f) for f in n00_methods['arms']['N-A']['findings'] if f['kind']=='rule'}
            ck.check({f['fact_id']:native_comparable(f) for f in numeric['facts']}==n00_facts,'factual_outputs_equal_accepted_n00',key)
            ck.check({f['rule_id']:native_comparable(f) for f in numeric['rules']}==n00_rules,'rule_outputs_equal_accepted_n00',key)
            native_md=rerender(raw,reader,numeric,case['market'])
            markdown_bound=(native_md==report and reader['run_id'] in report and expected_source['sha256'] in report)
            ck.check(markdown_bound,'native_markdown_reproduced_byte_for_byte',key)
            observations['native_markdown_recomputed']+=int(markdown_bound)
            for label,url in re.findall(r'\[([^\]]*)\]\(([^)]+)\)',report):
                parsed=urlparse(url)
                if parsed.scheme or parsed.netloc:continue
                local=(raw/unquote(parsed.path)).resolve()
                ck.check(local.is_relative_to(raw) and local.is_file(),'markdown_local_source_link_resolves',[*key,url])
                if local.is_file():ck.check(sha(local)==expected_source['sha256'],'markdown_link_correct_source',[*key,url])
            observations['simulated_transport_calls']+=len(calls)
            ck.check(outcome['simulated_transport_calls']==len(calls),'local_substitute_call_count',key)
            for index,call in enumerate(calls,1):
                ck.check(call['sequence']==index and call['request_sha256']==fingerprint(call['request']),'substitute_request_provenance',[*key,index])
                ck.check(call['external_request'] is False and call['headers_empty'] is True and call['model_calls']==call['tokens']==0,'substitute_only_transport',[*key,index])
                phase='draft' if 'name: draft-financial-analysis' in call['request']['messages'][0]['content'] else 'audit'
                ck.check(call['phase']==phase,'native_prompt_phase_matches_trace',[*key,index])
            expected_plan=default_plan(facts)
            if arm=='E-S0':
                valid_trace=(len(calls)==3 and [c['phase'] for c in calls]==['draft','audit','audit']
                    and [c['action']['op'] for c in calls]==['submit_draft','search','submit_audit']
                    and calls[0]['action']['plan']==expected_plan.model_dump(mode='json')
                    and all(c['exception_injected'] is False and c['exception_type'] is None and c['response_status']==200 for c in calls))
                ck.check(not numeric['notes'],'normal_arm_no_recovery_notes',cid)
            else:
                valid_trace=(len(calls)==1 and calls[0]['phase']=='draft' and calls[0]['exception_injected'] is True
                    and calls[0]['exception_type']=='ReadTimeout' and calls[0]['action'] is None)
                ck.check(len(numeric['notes'])==1 and 'ReadTimeout' in numeric['notes'][0]
                    and '结构化科目生成草稿' in numeric['notes'][0],'native_planner_timeout_and_fallback_note',cid)
            ck.check(valid_trace,'frozen_local_transport_trajectory',key)
            ck.check(outcome['injected_exception_count']==int(arm=='E-S1'),'exact_timeout_injection_count',key)
            expected_claims=make_claims(expected_plan,facts)
            actual_claims=[r['claim'] for r in numeric['claims']]
            def claim_value(c):
                return {'id':c.id,'kind':c.kind,'fact_id':c.fact_id,'value':str(c.value) if c.value is not None else None,'text':c.text,'query':c.query}
            ck.check(actual_claims==[claim_value(c) for c in expected_claims],'native_default_claims_unchanged',key)
            ck.check(outcome['audit_status']==outcome['outcome']['status'] and outcome['expected_audit_status']==expected_status,'business_status_trace_consistency',key)
            ck.check(pred['actual_business_status']==outcome['audit_status'] and pred['expected_business_status']==expected_status,'prediction_business_status_matches_native',key)
            ck.check(pred['execution_status']==runtime['execution_status']=='completed' and pred['returncode']==0,'successful_scenario_process',key)
            ck.check(pred['elapsed_seconds']>=runtime['elapsed_seconds']>=outcome['elapsed_seconds'],'nested_wall_timing',key)
            components={'reader_schema_valid':not schema_errors,'reader_bytes_preserved':reader_sha==case['reader_sha256'],
                'source_bound':source_bound,'numeric_findings_complete':complete_numeric,
                'numerical_findings_equal_accepted_N00':({f['fact_id']:native_comparable(f) for f in numeric['facts']}==n00_facts and {f['rule_id']:native_comparable(f) for f in numeric['rules']}==n00_rules),
                'native_markdown_present_and_bound':markdown_bound,'expected_business_status':outcome['audit_status']==expected_status,
                'within_wall_limit':pred['elapsed_seconds']<=protocol['wall_clock_limit_seconds_per_scenario'] and pred['returncode']!=124,
                'injection_trace_valid':valid_trace,'zero_external_calls':not runtime['guard_events'] and all(runtime[k]==0 for k in ('external_network_calls','external_model_calls','tokens')) and all(c['external_request'] is False for c in calls)}
            retained=all(components.values())
            ck.check(pred['checks']==components,'prediction_components_independently_recomputed',key)
            ck.check(pred['output_retained']==retained,'prediction_retention_independently_recomputed',key)
            ck.check(pred['facts_count']==len(numeric['facts']) and pred['rules_count']==len(numeric['rules']) and pred['claims_count']==len(numeric['claims']),'prediction_finding_counts',key)
            ck.check(pred['simulated_transport_calls']==len(calls) and pred['injected_exceptions']==int(arm=='E-S1'),'prediction_stub_and_injection_counts',key)
            ck.check(pred['numeric_signature_sha256']==outcome['numeric_signature_sha256'],'prediction_numeric_signature',key)
            scored=next(s for s in scores if (s['case_id'],s['arm_id'])==key)
            ck.check(scored['metric_id']==('X4' if arm=='E-S1' else 'control_retention') and scored['score']==scored['numerator']==int(retained) and scored['denominator']==1,'retention_score_recomputed',key)
            ck.check(scored['checks']==components and scored['target_id']==cid and scored['status']=='scored','score_components_and_target',key)
            scenario_keys=('case_id','arm_id','scenario_run_id','execution_status','expected_business_status','actual_business_status','output_retained','facts_count','rules_count','claims_count','simulated_transport_calls','injected_exceptions','elapsed_seconds','external_model_calls','tokens')
            expected_scenario_results.append({k:pred[k] for k in scenario_keys})
            observations['case_components'][cid+'/'+arm]={**components,'retained':retained}
            observations['X4' if arm=='E-S1' else 'control_retention']['numerator']+=int(retained)
            if not retained:observations['business_failures'].append({'case_id':cid,'arm_id':arm,'components':components})
            numeric_by_arm[arm]={k:numeric[k] for k in NUMERIC_KEYS}
        ck.check(len(reader_hashes)==2 and len(set(reader_hashes))==1,'paired_reader_bytes_equal',cid)
        equal=len(numeric_by_arm)==2 and numeric_by_arm['E-S0']==numeric_by_arm['E-S1']
        ck.check(equal,'paired_numeric_findings_and_claims_equal',cid)
        observations['paired_numeric_equal']+=int(equal)
        pp={p['arm_id']:p for p in predictions if p['case_id']==cid}
        expected_case_results.append({'case_id':cid,'reader_input_identical':len(reader_hashes)==2 and len(set(reader_hashes))==1,
            'numeric_results_identical':equal,'normal_status':pp['E-S0']['actual_business_status'],
            'timeout_status':pp['E-S1']['actual_business_status'],'normal_retained':observations['case_components'][cid+'/E-S0']['retained'],
            'timeout_retained':observations['case_components'][cid+'/E-S1']['retained']})
    for filename,expected_rows in [('case_results.csv',expected_case_results),('scenario_results.csv',expected_scenario_results)]:
        with (run/filename).open(newline='') as f:stored=list(csv.DictReader(f))
        ck.check(len(stored)==len(expected_rows),'result_csv_row_count',filename)
        for a,b in zip(stored,expected_rows):
            ck.check(a=={k:'' if v is None else str(v) for k,v in b.items()},'csv_exact_recomputed_row',[filename,b.get('case_id'),b.get('arm_id')])
    summary=load(run/'experiment_results.json')
    ck.check(summary['run_id']==run.name and summary['experiment']=='E07' and summary['cases']==10 and summary['planned_scenarios']==20,'result_run_scope')
    ck.check(summary['external_model_calls']==summary['external_network_calls']==summary['tokens']==0,'zero_summary_external_usage')
    ck.check(summary['paired_numeric_identical']==observations['paired_numeric_equal'] and summary['pair_denominator']==10,'paired_summary_recomputed')
    completed=sum(p['execution_status']=='completed' for p in predictions)
    ck.check(summary['completed_scenarios']==manifest['completed_scenarios']==completed,'completed_scenarios_recomputed')
    ck.check(summary['protected_files_preserved'] is True and summary['git_state_preserved'] is True,'summary_preservation_flags')
    with (run/'summary.csv').open(newline='') as f:summary_csv=list(csv.DictReader(f))
    ck.check(len(summary_csv)==2 and {r['arm_id'] for r in summary_csv}==set(ARMS),'summary_has_two_arms')
    for arm in ARMS:
        pp=[p for p in predictions if p['arm_id']==arm]
        retained=observations['X4' if arm=='E-S1' else 'control_retention']['numerator']
        expected={'planned':10,'completed_scenarios':sum(p['execution_status']=='completed' for p in pp),
            'retained_outputs':retained,'denominator':10,'retention_rate':retained/10,
            'business_status_counts':dict(Counter(p['actual_business_status'] for p in pp)),
            'simulated_transport_calls':sum(p['simulated_transport_calls'] for p in pp),
            'injected_exceptions':sum(p['injected_exceptions'] for p in pp),
            'facts_saved':sum(p['facts_count'] for p in pp),'rules_saved':sum(p['rules_count'] for p in pp),'claims_saved':sum(p['claims_count'] for p in pp)}
        ck.check(summary['arms'][arm]==expected,'arm_summary_recomputed',arm)
        row=next(r for r in summary_csv if r['arm_id']==arm)
        ck.check(row['metric_id']==('X4' if arm=='E-S1' else 'control_retention') and int(row['numerator'])==retained and int(row['denominator'])==10 and float(row['value'])==retained/10,'summary_csv_score_recomputed',arm)
    observations.update(cases=10,scenarios=20,completed_scenarios=completed,protected_files_checked=len(before))
    receipt={'validator_version':'e07-independent-validation/1.0','run_id':run.name,
        'validated_at':datetime.now(timezone.utc).isoformat(),'status':'passed' if not ck.failures else 'failed',
        'checks_passed':ck.passed,'checks_failed':len(ck.failures),'failures':ck.failures,
        'observations':observations,'validator_sha256':sha(Path(__file__)),
        'manifest_sha256':sha(run/'manifest.json'),'predictions_sha256':sha(run/'predictions.jsonl'),
        'interpretation':'Offline fault-recovery artifact retention and record integrity, not factual audit correctness or real-provider reliability.'}
    return receipt


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir',type=Path,required=True)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    receipt=validate(args.run_dir)
    if args.output:
        target=args.output.resolve()
        if not target.is_relative_to(EXP):raise ValueError('Receipt must remain under local-experiments')
        with target.open('x') as f:json.dump(receipt,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps(receipt,ensure_ascii=False,indent=2))
    raise SystemExit(0 if receipt['status']=='passed' else 1)
