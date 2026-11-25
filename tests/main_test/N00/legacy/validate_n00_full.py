"""Read-only verification of full N00 records, paired inputs and integrity.

No persisted predictions, references or scores are changed. The frozen scorer
is rerun in memory for reproducibility. The CLI prints a JSON receipt;
--output exclusively creates a separate receipt file.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / 'local-experiments'
ARMS = ('N-R', 'N-A')
RULES = ('BS1', 'BS2', 'IS1', 'CF1', 'CF2', 'CROSS1')
UNLABELLED = ('N1', 'N2', 'N3.1', 'N3.2', 'N4.1', 'N4.2', 'N5.1', 'N5.2', 'N6')
KEYS = ('protocol_version', 'run_id', 'exp_id', 'case_id', 'arm_id', 'attempt')


def sha(path):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def load(path):
    return json.loads(Path(path).read_text())


def rows(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


class Checks:
    def __init__(self):
        self.passed = 0
        self.failures = []

    def check(self, condition, name, detail=None):
        if condition:
            self.passed += 1
        else:
            self.failures.append({'check': name, 'detail': detail})


def current_git():
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT)
    return {'head': git('rev-parse', 'HEAD').decode().strip(),
            'branch': git('branch', '--show-current').decode().strip(),
            'status': git('status', '--porcelain', '--untracked-files=all').decode(),
            'tracked_diff_sha256': hashlib.sha256(git('diff', '--no-ext-diff', '--binary')).hexdigest(),
            'staged_diff_sha256': hashlib.sha256(git('diff', '--cached', '--no-ext-diff', '--binary')).hexdigest()}


def _source_equal(a, b):
    a, b = dict(a), dict(b)
    for source in (a, b):
        if source.get('path'):
            source['path'] = str((ROOT / source['path']).resolve())
    return a == b


def validate(run_dir, *, require_scores=False):
    run = Path(run_dir).resolve()
    if not run.is_relative_to(EXP / 'runs'):
        raise ValueError('run_dir must be beneath local-experiments/runs')
    check = Checks()
    observations = {'score_verification': 'not_checked', 'failed_conditions': []}
    manifest = load(run/'manifest.json')
    protocol = load(run/'protocol.json')
    cases = rows(run/'cases.jsonl')
    predictions = rows(run/'predictions.jsonl')
    findings = rows(run/'findings.jsonl')
    identities = rows(run/'identity_checks.jsonl')
    references = rows(run/'reference/identities.jsonl')
    targets = rows(run/'reference/targets.jsonl')
    freeze = load(run/'reference/freeze.json')
    case_ids = [c['case_id'] for c in cases]
    refmap = {r['case_id']: r for r in references}
    identity_map = {r['case_id']: r for r in identities}
    pairs = {(c, a) for c in case_ids for a in ARMS}
    check.check(len(cases) == len(set(case_ids)) == 10, 'ten_unique_cases')
    check.check(len(identities) == len(identity_map) == 10 and set(identity_map) == set(case_ids), 'ten_qc1_records')
    check.check(len(references) == len(refmap) == 10 and set(refmap) == set(case_ids), 'ten_reference_identities')
    check.check(len(targets) == 30 and len({t['target_id'] for t in targets}) == 30, 'thirty_unique_reference_targets')
    check.check(Counter(t['case_id'] for t in targets) == Counter({c: 3 for c in case_ids}), 'three_targets_per_case')
    check.check(len(predictions) == 20 and {(p['case_id'], p['arm_id']) for p in predictions} == pairs, 'twenty_complete_condition_positions')
    check.check(all(p['status'] in {'completed', 'failed'} and p['attempt'] == 1 for p in predictions), 'first_attempt_statuses')
    check.check(manifest['run_id'] == run.name and manifest['exp_id'] == 'N00', 'run_identity')
    check.check(manifest['protocol_version'] == protocol['protocol_version'], 'full_protocol_version')
    check.check(manifest['protocol_sha256'] == sha(run/'protocol.json'), 'copied_protocol_hash')
    check.check(manifest['cases_sha256'] == sha(run/'cases.jsonl'), 'cases_hash')
    check.check(manifest['reference_freeze_sha256'] == sha(run/'reference/freeze.json'), 'reference_freeze_hash')
    check.check((run/'requests.jsonl').stat().st_size == 0, 'zero_request_ledger')
    check.check(manifest['model'] is None and manifest['model_calls'] == manifest['tokens'] == 0, 'zero_model_manifest')
    check.check(manifest['budget'] == {'model_calls': 0, 'tokens': 0}, 'zero_budget')
    check.check(manifest['human_review_status'] == 'not_performed', 'human_review_not_falsely_claimed')
    check.check(manifest['git_before'] == manifest['git_after'] == current_git(), 'git_state_preserved')
    check.check(manifest['tree_preserved'] is True, 'tree_preservation_flag')
    check.check(manifest['source_hashes_before'] == manifest['source_hashes_after'], 'protected_file_maps_unchanged')
    check.check(manifest['protected_files_preserved'] is True, 'protected_file_flag')
    for path, expected in manifest['source_hashes_before'].items():
        check.check((ROOT/path).is_file() and sha(ROOT/path) == expected, 'protected_file_current_hash', path)
    for name, expected in manifest['code_sha256'].items():
        path = EXP/'src'/name
        check.check(path.is_file() and sha(path) == expected, 'execution_script_current_hash', name)
    for item in freeze['files']:
        check.check(sha(run/'reference'/item['path']) == item['sha256'], 'copied_reference_hash', item['path'])
    generator = freeze['generator']
    check.check(sha(ROOT/generator['path']) == generator['sha256'], 'reference_generator_hash')
    check.check(freeze['source_only'] is True and freeze['prediction_files_read'] is False, 'source_only_reference_provenance')
    check.check(freeze['human_review_status'] == 'not_performed', 'reference_human_status')
    check.check(freeze['sec_manifest_sha256'] == sha(ROOT/'annual-reports-10/sec-filings.json'), 'sec_manifest_hash')
    expected_findings = []
    expected_results = []
    completed = 0
    raw_methods = {}
    for case in cases:
        cid = case['case_id']
        raw = run/'raw'/cid
        pair = {p['arm_id']: p for p in predictions if p['case_id'] == cid}
        ref = refmap[cid]
        check.check(set(pair) == set(ARMS), 'paired_case_arms', cid)
        check.check(case['sources'] == ref['sources'] and case['input_sha256'] == fingerprint(case['sources']), 'source_input_fingerprint', cid)
        check.check(load(run/'inputs'/f'{cid}.json') == case, 'worker_case_input_unchanged', cid)
        for source in case['sources']:
            check.check(sha(ROOT/source['path']) == source['sha256'], 'original_source_hash', source['path'])
        runtime = load(raw/'runtime.json') if (raw/'runtime.json').exists() else {}
        reader = load(raw/'reader.json') if (raw/'reader.json').exists() else None
        methods = load(raw/'methods.json') if (raw/'methods.json').exists() else None
        source = load(raw/'source.json') if (raw/'source.json').exists() else None
        vendor = load(raw/'vendor_guard.json') if (raw/'vendor_guard.json').exists() else {}
        check.check(not runtime.get('network_or_write_guard_events') and not vendor.get('events'), 'no_isolation_guard_events', cid)
        report = reader.get('report', {}) if reader else {}
        doc = report.get('document', {})
        source_ok = bool(source) and any(s['sha256'] == source.get('sha256') for s in case['sources'])
        period_ok = report.get('fiscal_year') == case['fiscal_year'] and doc.get('period_end') == case['period_end']
        issuer_ok = report.get('company_name') == case['symbol'] and doc.get('company_name') == case['symbol']
        accession_ok = case['market'] == 'CN' or bool(source and source.get('accession') == case['accession'])
        reference_ok = ref['identity_passed'] is True and all(v is True for v in ref['identity_checks'].values())
        qc = {'source_identity_reference':reference_ok, 'source_binding':source_ok,
              'reader_period':period_ok, 'reader_issuer':issuer_ok, 'accession_binding':accession_ok}
        check.check(identity_map[cid]['checks'] == qc and identity_map[cid]['passed'] == all(qc.values()), 'qc1_recomputed', cid)
        if source and case['market'] == 'US':
            check.check(source.get('cik') == ref['cik'] and source.get('period_end') == ref['period_end'], 'sec_source_cik_period', cid)
            check.check('/'+case['accession'].replace('-', '')+'/' in source.get('url', ''), 'sec_source_url_accession', cid)
        if reader:
            usage = reader['llm_usage']
            check.check(all(usage.get(k) == 0 for k in ('calls','prompt_tokens','completion_tokens')), 'reader_zero_usage', cid)
        statuses = {p['status'] for p in pair.values()}
        check.check(len(statuses) == 1, 'paired_execution_status_consistency', cid)
        if 'completed' not in statuses:
            observations['failed_conditions'].extend({'case_id':cid, 'arm_id':a, 'error_code':p.get('error_code')} for a,p in pair.items())
            check.check(all(p.get('error_code') and p.get('result') is None for p in pair.values()), 'failure_explicitly_recorded', cid)
            continue
        completed += 2
        check.check(runtime.get('status') == 'completed' and runtime.get('schema_errors') == [], 'completed_runtime_valid_schema', cid)
        check.check(reader is not None and methods is not None and source is not None, 'completed_raw_artifacts_present', cid)
        if not (reader and methods and source):
            continue
        raw_methods[cid] = methods
        check.check(_source_equal(methods['shared']['source'], source), 'methods_same_source', cid)
        facts = [f for statement in reader['report']['statements'] for f in statement['facts']]
        fact_ids = {f['fact_id'] for f in facts}
        check.check(len(facts) == len(fact_ids) == methods['shared']['fact_count'], 'reader_fact_ids_unique_and_counted', cid)
        cells = methods['shared']['cells']
        check.check(len(cells) == len({c['fact_id'] for c in cells}) == methods['shared']['matched_cell_count'], 'shared_cell_count_and_uniqueness', cid)
        check.check({c['fact_id'] for c in cells} <= fact_ids, 'shared_cells_bind_reader_facts', cid)
        cell_hash = fingerprint(cells)
        reader_hash = fingerprint(reader)
        check.check(methods['shared']['shared_cells_sha256'] == cell_hash, 'shared_cells_hash', cid)
        check.check(methods['shared']['reader_fingerprint'] == reader_hash, 'shared_reader_fingerprint', cid)
        check.check(methods['shared']['rule_ids'] == list(RULES), 'shared_rule_set', cid)
        by_arm_rules = {}
        for arm in ARMS:
            pred = pair[arm]
            result = methods['arms'][arm]
            arm_findings = result['findings']
            rule_rows = [f for f in arm_findings if f['kind'] == 'rule']
            fact_rows = [f for f in arm_findings if f['kind'] == 'fact']
            by_arm_rules[arm] = rule_rows
            check.check(result['status'] == 'completed' and result['model_calls'] == result['tokens'] == 0, 'arm_complete_without_model', [cid,arm])
            check.check(pred['reader_sha256'] == sha(raw/'reader.json'), 'prediction_reader_file_hash', [cid,arm])
            check.check(pred['input_sha256'] == case['input_sha256'], 'prediction_original_input_hash', [cid,arm])
            check.check(pred['shared_cells_sha256'] == result['shared_cells_sha256'] == cell_hash, 'paired_cell_input_hash', [cid,arm])
            check.check(result['reader_fingerprint'] == reader_hash, 'paired_reader_input_hash', [cid,arm])
            check.check(tuple(r['rule_id'] for r in rule_rows) == RULES and len(rule_rows) == 6, 'six_rule_positions_retained', [cid,arm])
            check.check(all(f['status'] in {'verified','difference','review'} for f in arm_findings), 'finding_status_dictionary', [cid,arm])
            check.check(result['status_counts'] == dict(Counter(f['status'] for f in arm_findings)), 'arm_status_counts_recomputed', [cid,arm])
            check.check(result['rule_findings'] == 6 and result['fact_findings'] == len(fact_rows), 'arm_type_counts', [cid,arm])
            check.check(pred['result'] == {'findings':len(arm_findings), 'status_counts':result['status_counts']}, 'prediction_counts_match_raw', [cid,arm])
            if arm == 'N-R':
                check.check(not fact_rows and len(arm_findings) == 6, 'nr_does_not_expose_fact_findings', cid)
            else:
                check.check(len(fact_rows) == len(facts) and {f['fact_id'] for f in fact_rows} == fact_ids, 'na_covers_every_reader_fact', cid)
            key = {k:pred[k] for k in KEYS}
            expected_findings.extend({**key,**f} for f in arm_findings)
            expected_results.append({'case_id':cid, 'arm_id':arm,
                **{'rules_'+s:sum(f['status']==s for f in rule_rows) for s in ('verified','difference','review')},
                **{'facts_'+s:sum(f['status']==s for f in fact_rows) for s in ('verified','difference','review')}})
        check.check(by_arm_rules['N-R'] == by_arm_rules['N-A'], 'paired_rule_findings_identical', cid)
    check.check(findings == expected_findings, 'flat_findings_exactly_match_raw_arms')
    check.check(manifest['completed_runs'] == completed, 'completed_count_matches_manifest')
    check.check(len([f for f in findings if f['kind']=='rule']) == completed*6, 'rule_count_retains_all_completed_positions')
    with (run/'results.csv').open(newline='') as handle:
        result_rows = list(csv.DictReader(handle))
    check.check(len(result_rows) == 20 and {(r['case_id'],r['arm_id']) for r in result_rows} == pairs, 'twenty_result_csv_rows')
    for expected in expected_results:
        matches = [r for r in result_rows if r['case_id']==expected['case_id'] and r['arm_id']==expected['arm_id']]
        check.check(len(matches)==1 and all(int(matches[0][k])==v for k,v in expected.items() if k not in ('case_id','arm_id')), 'result_csv_counts_recomputed', [expected['case_id'],expected['arm_id']])
    result = load(run/'results.json')
    check.check(result['identity_passed'] == sum(r['passed'] for r in identities) and result['identity_denominator']==10, 'qc1_summary_recomputed')
    for arm in ARMS:
        expected_totals = {key:sum(r[key] for r in expected_results if r['arm_id']==arm)
                           for key in ('rules_verified','rules_difference','rules_review','facts_verified','facts_difference','facts_review')}
        expected_totals['completed'] = sum(p['status']=='completed' and p['arm_id']==arm for p in predictions)
        check.check(result['arms'][arm] == expected_totals, 'arm_summary_counts_recomputed', arm)
    score_path = run/'scores.jsonl'
    if score_path.exists():
        scores = rows(score_path)
        from score_n00_full import score_run
        recomputed = score_run(run, run/'reference/targets.jsonl', write=False)
        check.check(recomputed['records'] == scores, 'all_scores_recomputed_in_memory_identically')
        observations['score_recomputation'] = '300 records compared; frozen scorer reused in read-only mode'
        score_counts = Counter(s['metric_id'] for s in scores)
        check.check(score_counts == Counter({'N7.1':60,'N7.2':60,**{m:20 for m in UNLABELLED}}), 'score_metric_row_counts')
        check.check(len({(s['case_id'],s['arm_id'],s['metric_id'],s['target_id']) for s in scores})==300, 'score_rows_unique')
        target_pairs = {(t['case_id'],a,t['target_id']) for t in targets for a in ARMS}
        reference_hash = sha(run/'reference/targets.jsonl')
        for metric in ('N7.1','N7.2'):
            check.check({(s['case_id'],s['arm_id'],s['target_id']) for s in scores if s['metric_id']==metric}==target_pairs, 'all_target_arm_scores_present', metric)
        for score in scores:
            ident=(score['case_id'],score['arm_id'],score['metric_id'],score['target_id'])
            check.check(score['reference_sha256']==reference_hash and score['provisional'] is True
                and score['human_review_status']=='not_performed' and score['run_id']==run.name, 'score_reference_and_run_provenance', ident)
            if score['metric_id']=='N7.1':
                check.check(score['status']=='scored' and score['score'] in (0,1)
                    and score['numerator']==score['score'] and score['denominator']==1, 'exact_location_score_shape', ident)
                check.check(bool(score['exact_hits'])==bool(score['score']), 'exact_hits_match_score', ident)
                check.check(all(h in score['candidate_evidence'] for h in score['exact_hits']), 'exact_hits_are_submitted_candidates', ident)
                native = raw_methods.get(score['case_id'],{}).get('arms',{}).get(score['arm_id'],{}).get('findings',[])
                native_evidence = {canonical(e) for f in native for e in f.get('evidence',[])}
                check.check(all(canonical(h['evidence']) in native_evidence for h in score['exact_hits']), 'exact_hits_exist_in_native_output', ident)
            elif score['metric_id']=='N7.2':
                check.check(score['status']=='awaiting_human' and score['score'] is None
                    and score['numerator'] is None and score['denominator']==1, 'equivalent_location_pending', ident)
            else:
                check.check(score['status']=='not_applicable' and score['score'] is None
                    and score['numerator'] is None and score['denominator'] is None, 'unlabelled_metrics_remain_null', ident)
        with (run/'reference_scores.csv').open(newline='') as handle:
            score_csv=list(csv.DictReader(handle))
        check.check(len(score_csv)==len(scores), 'reference_csv_row_count')
        for source_row,csv_row in zip(scores,score_csv):
            check.check(all(csv_row.get(k)==('' if source_row.get(k) is None else str(source_row[k])) for k in csv_row), 'reference_csv_matches_jsonl')
        observations['score_verification'] = 'structural_and_provenance_checked; does_not_replace_human_adjudication'
        observations['N7.1']={arm:{'numerator':sum(s['numerator'] for s in scores if s['metric_id']=='N7.1' and s['arm_id']==arm),
                                  'denominator':sum(s['denominator'] for s in scores if s['metric_id']=='N7.1' and s['arm_id']==arm)} for arm in ARMS}
        if (run/'scoring_manifest.json').exists():
            scoring=load(run/'scoring_manifest.json')
            plan=load(run/'scoring_plan.json')
            check.check(scoring['scorer_sha256']==plan['scorer_sha256'], 'frozen_scorer_hash_mapping')
            for path,expected_hash in plan['scorer_sha256'].items():
                check.check(sha(ROOT/path)==expected_hash, 'scorer_and_fixture_current_hash', path)
            check.check(scoring['summary_script_sha256']==sha(EXP/'src/summarize_n00_full.py'), 'summary_script_current_hash')
            for path,expected_hash in scoring['outputs'].items():
                check.check(sha(run/path)==expected_hash, 'scoring_output_hash', path)
            check.check(scoring['reference_sha256']==reference_hash and scoring['provisional'] is True
                and scoring['human_review_status']=='not_performed' and scoring['model_calls']==scoring['tokens']==0,
                'scoring_manifest_provenance')
            observations['scoring_manifest_sha256']=sha(run/'scoring_manifest.json')
            with (run/'summary.csv').open(newline='') as handle:
                summary_rows=list(csv.DictReader(handle))
            check.check(len(summary_rows)==38 and len({(r['arm_id'],r['metric_id']) for r in summary_rows})==38,
                        'summary_19_metrics_per_arm')
            for row in summary_rows:
                arm,metric=row['arm_id'],row['metric_id']
                if metric in ('N7.1','QC1','execution_completed'):
                    if metric=='N7.1':
                        expected=observations['N7.1'][arm]
                    elif metric=='QC1':
                        expected={'numerator':sum(r['passed'] for r in identities),'denominator':10}
                    else:
                        expected={'numerator':sum(p['status']=='completed' and p['arm_id']==arm for p in predictions),'denominator':10}
                    check.check(int(row['numerator'])==expected['numerator'] and int(row['denominator'])==expected['denominator']
                        and abs(float(row['value'])-expected['numerator']/expected['denominator'])<1e-12,
                        'summary_metric_recomputed', [arm,metric])
                elif metric=='N7.2':
                    check.check(row['numerator']==row['value']=='' and row['denominator']=='30'
                        and row['scoring_status']=='awaiting_human' and row['n_pending']=='30', 'summary_equivalence_pending', arm)
                elif metric in UNLABELLED:
                    check.check(row['numerator']==row['denominator']==row['value']==''
                        and row['scoring_status']=='not_applicable', 'summary_unlabelled_null', [arm,metric])
                else:
                    kind,status=metric.split('_status_')
                    ff=[f for f in findings if f['arm_id']==arm and f['kind']==kind]
                    if ff:
                        check.check(int(row['numerator'])==sum(f['status']==status for f in ff)
                            and int(row['denominator'])==len(ff), 'summary_finding_frequencies_recomputed', [arm,metric])
                    else:
                        check.check(row['numerator']==row['denominator']==row['value']=='' and row['scoring_status']=='not_applicable',
                                    'summary_absent_finding_type_null', [arm,metric])
                check.check(int(row['n_completed'])+int(row['n_pending'])+int(row['n_failed'])==int(row['n_planned']),
                            'summary_status_partition', [arm,metric])
            experiment=load(run/'experiment_results.json')
            check.check(experiment['planned_cases']==10 and experiment['planned_arm_runs']==20
                and experiment['completed_arm_runs']==completed and experiment['execution_complete']==(completed==20), 'experiment_execution_summary')
            check.check(experiment['identity']=={'numerator':sum(r['passed'] for r in identities),'denominator':10}, 'experiment_identity_summary')
            check.check(experiment['model_calls']==experiment['tokens']==0
                and experiment['human_review_status']=='not_performed' and experiment['human_calibration_acceptance']=='pending', 'experiment_provisional_status')
            for arm in ARMS:
                check.check(experiment['arms'][arm]['N7.1_provisional']==observations['N7.1'][arm]
                    and experiment['arms'][arm]['N7.2'] is None, 'experiment_location_summary', arm)
            with (run/'case_results.csv').open(newline='') as handle:
                case_results=list(csv.DictReader(handle))
            check.check(len(case_results)==10 and {r['case_id'] for r in case_results}==set(case_ids), 'case_summary_complete')
            for row in case_results:
                cid=row['case_id']
                check.check(row['identity_passed']==str(identity_map[cid]['passed'])
                    and row['location_denominator_per_arm']=='3' and row['human_review_status']=='not_performed', 'case_summary_identity_and_denominator', cid)
                for arm in ARMS:
                    prefix=arm.replace('-','_')
                    expected=sum(s['score'] for s in scores if s['case_id']==cid and s['arm_id']==arm and s['metric_id']=='N7.1')
                    check.check(int(row[prefix+'_exact_location_provisional'])==expected, 'case_summary_location_recomputed', [cid,arm])
        elif require_scores:
            check.check(False, 'required_scoring_manifest_present')
    elif require_scores:
        check.check(False, 'required_score_files_present')
    observations.update({'cases':len(cases), 'condition_rows':len(predictions), 'completed_conditions':completed,
        'rule_findings':sum(f['kind']=='rule' for f in findings), 'fact_findings':sum(f['kind']=='fact' for f in findings),
        'qc1_passed':sum(r['passed'] for r in identities), 'qc1_denominator':10,
        'protected_files_checked':len(manifest['source_hashes_before'])})
    return {'validator_version':'n00-full-validation/1.0', 'run_id':run.name,
        'validated_at':datetime.now(timezone.utc).isoformat(),
        'status':'failed' if check.failures else 'passed_with_execution_failures' if observations['failed_conditions'] else 'passed',
        'checks_passed':check.passed, 'checks_failed':len(check.failures), 'failures':check.failures,
        'observations':observations, 'validator_sha256':sha(Path(__file__)),
        'manifest_sha256':sha(run/'manifest.json'), 'predictions_sha256':sha(run/'predictions.jsonl'),
        'findings_sha256':sha(run/'findings.jsonl'), 'scores_sha256':sha(score_path) if score_path.exists() else None,
        'interpretation':'Record integrity and reproducible counts, not a claim that financial statements or all findings are correct.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, required=True)
    parser.add_argument('--require-scores', action='store_true')
    parser.add_argument('--output', type=Path)
    args=parser.parse_args()
    try:
        result=validate(args.run_dir, require_scores=args.require_scores)
    except Exception as exc:
        result={'validator_version':'n00-full-validation/1.0', 'status':'error',
                'error_type':type(exc).__name__, 'error':str(exc),
                'run_dir':str(args.run_dir), 'validator_sha256':sha(Path(__file__))}
    payload=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    if args.output:
        path=args.output.resolve()
        if not path.is_relative_to(EXP):
            parser.error('--output must be beneath local-experiments')
        with path.open('x') as handle:
            handle.write(payload)
    print(payload,end='')
    return 0 if result['status'] in {'passed','passed_with_execution_failures'} else 1


if __name__=='__main__':
    raise SystemExit(main())
