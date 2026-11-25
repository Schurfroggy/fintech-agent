"""Provisional N00 location scoring against source-only, AI-assisted references.

No human-adjudicated accuracy is claimed. N7.1 is provisional; N7.2 and audit
error/clean-target metrics remain null where human labels have not been supplied.
Definitions are fixed without inspecting current-run method outputs.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / 'local-experiments'
DEFAULT_REFERENCE = EXP / 'manifests/n00-full-v1/reference/targets.jsonl'
SCORER_VERSION = 'n00-full-location/1.0'
UNLABELLED_METRICS = ('N1', 'N2', 'N3.1', 'N3.2', 'N4.1', 'N4.2', 'N5.1', 'N5.2', 'N6')


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def normalize_text(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text or ''))


def pdf_row_label(text):
    # Removing *all* numeric tokens joins labels split around amounts by PDF
    # text extraction. It cannot turn a different financial row into a match.
    text = unicodedata.normalize('NFKC', text or '')
    text = re.sub(r'[-+−]?\d[\d,]*(?:\.\d+)?', '', text)
    return re.sub(r'\s+', '', text).strip(':：')


def _fact_ids(reader, target):
    return {fact['fact_id'] for statement in (reader or {}).get('report', {}).get('statements', [])
            for fact in statement.get('facts', [])
            if fact.get('statement') == target['statement']
            and fact.get('canonical_name') == target['canonical_name']
            and fact.get('consolidation_scope') == target['scope']
            and not fact.get('is_comparative')}


def candidate_evidence(reader, methods, arm_id, target):
    """Use only findings related to this current target, not all document evidence."""
    ids = _fact_ids(reader, target)
    findings = (methods or {}).get('arms', {}).get(arm_id, {}).get('findings', [])
    found = {}
    for finding in findings:
        relevant = finding.get('kind') == 'fact' and arm_id == 'N-A' and finding.get('fact_id') in ids
        if finding.get('kind') == 'rule':
            operands = {key for group in finding.get('candidate_fact_ids', {}).values() for key in group}
            relevant = bool(operands & ids)
        if not relevant:
            continue
        for evidence in finding.get('evidence', []):
            key = canonical(evidence)
            record = found.setdefault(key, {'evidence': evidence, 'finding_targets': []})
            record['finding_targets'].append(finding['target_id'])
    return sorted(ids), list(found.values())


def _matching_cells(methods, ids, evidence):
    return [cell for cell in (methods or {}).get('shared', {}).get('cells', [])
            if cell.get('fact_id') in ids and canonical(cell.get('evidence', {})) == canonical(evidence)]


def _period_end(cell, evidence, methods):
    if cell.get('period_end'):
        return cell['period_end']
    fiscal_ends = methods.get('shared', {}).get('source_index', {}).get('fiscal_ends', {})
    date = fiscal_ends.get(str(cell.get('year')), fiscal_ends.get(cell.get('year')))
    if date:
        return date
    # An explicit printed end date is sufficient; a bare fiscal year is not.
    match = re.fullmatch(r'(20\d{2})年(\d{1,2})月(\d{1,2})日', normalize_text(evidence.get('column')))
    return f'{int(match[1]):04}-{int(match[2]):02}-{int(match[3]):02}' if match else None


def match_pdf(target, evidence, cells, methods):
    expected = target['evidence']
    if evidence.get('page') != expected['physical_pdf_page']:
        return False, 'physical_page_mismatch'
    if pdf_row_label(evidence.get('text')) != pdf_row_label(expected['text']):
        return False, 'row_label_mismatch'
    if '合并资产负债表' not in normalize_text(evidence.get('section')):
        return False, 'consolidated_statement_not_identified'
    if not re.search(r'-c1$', evidence.get('id', '')):
        return False, 'not_current_first_amount_column'
    for cell in cells:
        if (cell.get('statement') == target['statement'] and cell.get('scope') == target['scope']
                and _period_end(cell, evidence, methods) == target['period_end']):
            return True, 'same_source_physical_page_exact_row_label_and_closing_period_column'
    return False, 'closing_period_cell_not_bound_to_target_fact'


class HtmlRows:
    """Resolve broad citation anchors only when they identify one exact DOM row."""
    def __init__(self, path):
        from lxml import etree
        self.tree = etree.parse(str(path), etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
        self.by_id = {}
        for node in self.tree.iter():
            if isinstance(node.tag, str) and node.get('id'):
                self.by_id.setdefault(node.get('id'), []).append(node)

    @staticmethod
    def row(node):
        return next((n for n in [node, *node.iterancestors()]
                     if isinstance(n.tag, str) and n.tag.rsplit('}', 1)[-1] == 'tr'), None)

    def same_row(self, anchor, expected_anchor, text):
        refs, desired = self.by_id.get(anchor, []), self.by_id.get(expected_anchor, [])
        if len(refs) != 1 or len(desired) != 1:
            return False
        # An explicit inline fact for another column is not a row-level
        # citation. Do not reinterpret a prior-period inline anchor as current.
        if refs[0].tag.rsplit('}', 1)[-1] in {'nonFraction', 'nonNumeric'}:
            return False
        expected_row = self.row(desired[0])
        if expected_row is None:
            return False
        candidate = self.row(refs[0])
        if candidate is not None:
            return candidate is expected_row
        matching = [node for node in refs[0].iter()
                    if isinstance(node.tag, str) and node.tag.rsplit('}', 1)[-1] == 'tr'
                    and normalize_text(''.join(node.itertext())) == normalize_text(text)]
        return len(matching) == 1 and matching[0] is expected_row


def match_html(target, evidence, cells, html_rows=None):
    expected = target['evidence']
    period = target['period_end']
    if evidence.get('column') != period:
        return False, 'html_period_column_mismatch'
    if not any(cell.get('statement') == target['statement'] and cell.get('scope') == target['scope']
               and cell.get('period_end') == period for cell in cells):
        return False, 'html_cell_not_bound_to_target_fact'
    anchor = evidence.get('anchor')
    primary = expected['inline_anchor']
    if anchor == primary and evidence.get('id') == 'ix-' + primary:
        return True, 'same_source_primary_inline_anchor_and_period'
    if anchor and html_rows and html_rows.same_row(anchor, primary, evidence.get('text', '')):
        return True, 'same_source_unique_primary_dom_row_and_period'
    return False, 'primary_dom_location_not_established'


def score_target(reader, methods, arm_id, target, *, html_rows=None, source_integrity=True):
    ids, candidates = candidate_evidence(reader, methods, arm_id, target)
    source = (methods or {}).get('shared', {}).get('source') or {}
    source_ok = source_integrity and source.get('sha256') == target['source_sha256']
    exact_hits, diagnostics, equivalent_candidates = [], [], []
    alternatives = {item.get('inline_anchor') for item in target.get('accepted_equivalent_evidence', [])}
    for candidate in candidates:
        evidence = candidate['evidence']
        cells = _matching_cells(methods, ids, evidence)
        if not source_ok:
            hit, reason = False, 'source_fingerprint_mismatch_or_not_verified'
        elif target['evidence']['kind'] == 'pdf':
            hit, reason = match_pdf(target, evidence, cells, methods)
        else:
            hit, reason = match_html(target, evidence, cells, html_rows)
        diagnostics.append({'evidence_id':evidence.get('id'), 'exact':hit, 'reason':reason})
        if hit:
            exact_hits.append(candidate)
        if evidence.get('anchor') in alternatives and evidence.get('anchor') is not None:
            equivalent_candidates.append(candidate)
    return {'score':int(bool(exact_hits)), 'source_integrity':source_ok, 'candidate_fact_ids':ids,
            'candidate_evidence':candidates, 'exact_hits':exact_hits, 'diagnostics':diagnostics,
            'equivalent_candidates_unadjudicated':equivalent_candidates,
            'reason':('primary_reference_location_matched' if exact_hits else
                      'no_related_target_evidence' if not candidates else 'primary_reference_location_not_matched')}


def score_run(run_dir: Path, reference_path: Path = DEFAULT_REFERENCE, *, write: bool = True):
    run_dir, reference_path = Path(run_dir).resolve(), Path(reference_path).resolve()
    if not run_dir.is_relative_to(EXP):
        raise ValueError('run_dir must be inside local-experiments')
    refs = read_jsonl(reference_path)
    freeze = json.loads(reference_path.with_name('freeze.json').read_text())
    ref_sha = sha256(reference_path)
    expected_sha = next(x['sha256'] for x in freeze['files'] if x['path'] == reference_path.name)
    if ref_sha != expected_sha:
        raise ValueError('Frozen reference hash mismatch')
    cases = read_jsonl(run_dir/'cases.jsonl')
    manifest = json.loads((run_dir/'manifest.json').read_text())
    case_ids = {case['case_id'] for case in cases}
    if len(case_ids) != len(cases) or case_ids != {ref['case_id'] for ref in refs}:
        raise ValueError('Reference and case identities do not match exactly')
    if len({ref['target_id'] for ref in refs}) != len(refs):
        raise ValueError('Duplicate reference target ID')
    records = []
    for case in cases:
        case_id = case['case_id']
        raw = run_dir/'raw'/case_id
        def optional(name):
            return json.loads((raw/name).read_text()) if (raw/name).exists() else {}
        reader, methods = optional('reader.json'), optional('methods.json')
        targets = [ref for ref in refs if ref['case_id'] == case_id]
        for arm in ('N-R','N-A'):
            common = {'protocol_version':manifest.get('protocol_version','n00-full/1.0'),
                'run_id':manifest.get('run_id',run_dir.name), 'exp_id':'N00', 'case_id':case_id,
                'arm_id':arm, 'attempt':1, 'scorer_version':SCORER_VERSION,
                'reference_version':freeze['reference_version'], 'reference_sha256':ref_sha,
                'provisional':True, 'human_review_status':'not_performed',
                'prediction_ref':f'raw/{case_id}/methods.json#/arms/{arm}', 'manual_review_ref':None}
            for target in targets:
                source_path = ROOT/target['source_path']
                source_integrity = source_path.is_file() and sha256(source_path) == target['source_sha256']
                html = HtmlRows(source_path) if source_integrity and target['evidence']['kind']=='html' else None
                detail = score_target(reader, methods, arm, target, html_rows=html, source_integrity=source_integrity)
                records.append({**common, 'metric_id':'N7.1', 'target_id':target['target_id'],
                    'reference_status':target['reference_status'], 'unit':'ratio', 'status':'scored',
                    'score':detail['score'], 'numerator':detail['score'], 'denominator':1,
                    'execution_status':methods.get('arms',{}).get(arm,{}).get('status','failed'), **detail})
                records.append({**common, 'metric_id':'N7.2', 'target_id':target['target_id'],
                    'reference_status':target['reference_status'], 'unit':'ratio', 'status':'awaiting_human',
                    'score':None, 'numerator':None, 'denominator':1,
                    'reason':'Equivalent-location acceptance requires independent human adjudication.',
                    'equivalent_candidates_unadjudicated':detail['equivalent_candidates_unadjudicated']})
            for metric in UNLABELLED_METRICS:
                records.append({**common, 'metric_id':metric, 'target_id':case_id+':unlabelled-audit-targets',
                    'reference_status':'no_adjudicated_error_or_clean_target_labels', 'unit':'ratio',
                    'status':'not_applicable', 'score':None, 'numerator':None, 'denominator':None,
                    'reason':'Three source-location references do not establish error, clean-control, complete rule-set, or insufficient-evidence ground truth.'})
    if write:
        paths = [run_dir/'scores.jsonl', run_dir/'reference_scores.csv']
        if any(p.exists() for p in paths):
            raise FileExistsError('Preserve prior scoring outputs; use write=False to recompute.')
        with paths[0].open('x') as stream:
            for row in records:
                stream.write(canonical(row)+'\n')
        fields = ['run_id','exp_id','case_id','arm_id','metric_id','target_id','score','numerator',
                  'denominator','status','provisional','reference_status','human_review_status','reason']
        with paths[1].open('x', newline='') as stream:
            writer=csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(records)
    exact=[r for r in records if r['metric_id']=='N7.1']
    return {'scorer_version':SCORER_VERSION, 'provisional':True, 'reference_sha256':ref_sha,
        'records':records, 'N7.1':{arm:{'numerator':sum(r['score'] for r in exact if r['arm_id']==arm),
            'denominator':sum(r['denominator'] for r in exact if r['arm_id']==arm)} for arm in ('N-R','N-A')}}


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, required=True)
    parser.add_argument('--reference', type=Path, default=DEFAULT_REFERENCE)
    args=parser.parse_args()
    result=score_run(args.run_dir,args.reference)
    print(canonical({k:v for k,v in result.items() if k!='records'}))
