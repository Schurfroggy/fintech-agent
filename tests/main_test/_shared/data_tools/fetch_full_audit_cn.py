"""Retrieve pinned full public FinRule-Bench and CFQA repositories for the full experiment plan."""
import argparse
import csv
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from full_data_io import ROOT, github, save


SOURCES = {
    'finrule-bench': ('arunvignesh28/FinRule-Bench', '1fd7ba1036f542b77eaac978427ce99f84a54f82'),
    'cfqa': ('ygan/CFQA', '61c9ec3c4335d0411a1735cd228af8b3ead114fc'),
}


def cfqa_summary(target, dest):
    splits = []
    for p in sorted((target/'dataset').rglob('*.json')):
        data = json.loads(p.read_text())
        splits.append({'path':str(p.relative_to(target)), 'records':len(data),
                       'split_scheme':p.parent.name, 'split':p.stem.rsplit('_',1)[1]})
    test = json.loads((target/'dataset/split_by_company/split_by_company_test.json').read_text())
    manifest = dest/'company_test_pdf_pairing_requirements.jsonl'
    requirements = []
    for row in test:
        requirements.append({'case_id':row['id'], 'stock_code':row['股票代码'],
            'company':row['公司'], 'year_mentions':sorted(set(re.findall(r'(?:19|20)\d{2}',row['问题']))),
            'source_pdf_physical_pages_1_based':row['答案出自'],
            'status':'requires_source_pdf_verification'})
    manifest.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in requirements))
    tuples = {(row['stock_code'],year) for row in requirements for year in row['year_mentions']}
    return {
        'status':'official_qa_complete_source_pdf_pairing_pending',
        'experiment_ids':['E05'],
        'splits':splits,
        'records_per_split_scheme':{scheme:sum(x['records'] for x in splits if x['split_scheme']==scheme)
                                   for scheme in ['split_by_company','split_by_year']},
        'counting_note':'The two split schemes reorganize the benchmark; they must not be added as independent questions. Example predictions are excluded.',
        'source_pdf_count':len(list(target.rglob('*.pdf'))),
        'company_test_pairing_inventory':{'path':manifest.name,'questions':len(requirements),
            'stock_codes':len({row['stock_code'] for row in requirements}),
            'candidate_company_year_mentions':len(tuples),
            'questions_without_explicit_year':sum(not row['year_mentions'] for row in requirements)},
        'limitations':[
            'The official release contains questions, answers, page annotations and evaluation code, but does not include the original annual-report PDFs.',
            'E05 end-to-end PDF experiments require matching report versions from official exchanges or CNINFO; this download alone does not complete that pairing.',
            'The pairing inventory extracts year mentions, not validated report identifiers. Multiple mentioned years may occur in a single source report.',
            'Answer page annotations use 1-based PDF physical page order, not printed page labels. Verify report version and page alignment before evaluation.',
            'The official primary metric uses an LLM evaluator. No evaluator or model request was executed during acquisition.',
        ],
    }


def finrule_summary(target, dest):
    root = target/'data'
    data_files = sorted(p for p in root.rglob('*') if p.is_file())
    md_counts = []
    for p in sorted(root.rglob('*.md')):
        titles = re.findall(r'^#{2,3} (.+)$',p.read_text(),re.MULTILINE)
        md_counts.append({'path':str(p.relative_to(target)), 'table_headers':len(titles),
                          'unique_table_headers':len(set(titles))})
    truth_counts = []
    discrepancies = []
    for p in sorted((root/'multi_rule_violation').rglob('*truth.json')):
        obj = json.loads(p.read_text())
        truth = obj['ground_truth']
        md = p.with_name(p.name.replace('-truth.json','.md'))
        headers = re.findall(r'^#{2,3} (.+)$',md.read_text(),re.MULTILINE)
        counts = {'path':str(p.relative_to(target)), 'ground_truth_entries':len(truth),
                  'declared_total_companies':obj['metadata'].get('total_companies'),
                  'markdown_table_headers':len(headers), 'unique_markdown_table_headers':len(set(headers)),
                  'unlabelled_table_headers':len(set(headers)-set(truth)),
                  'truth_keys_without_table_header':len(set(truth)-set(headers)),
                  'label_cardinality_counts':dict(Counter(len(row['errors']) for row in truth.values()))}
        truth_counts.append(counts)
        if counts['declared_total_companies'] != len(truth) or len(headers) != len(truth):
            discrepancies.append(counts)
    csv_counts = []
    for p in sorted(root.rglob('*.csv')):
        with p.open(newline='') as f:
            csv_counts.append({'path':str(p.relative_to(target)), 'validation_records':sum(1 for _ in csv.DictReader(f))})
    save(dest/'table_inventory.json',{'markdown_tables':md_counts,'multi_rule_truth':truth_counts,
                                    'validator_outputs':csv_counts,'upstream_count_discrepancies':discrepancies})
    primary_single = [x for x in md_counts if re.fullmatch(
        r'data/single_rule_violation/(BS|CF|SI|SE)_data/(BS|CF|SI|SE)-\d{2}\.md',x['path'])]
    return {
        'status':'official_repository_and_data_complete',
        'experiment_ids':['N04'],
        'official_split':'No train/dev/test partition is declared in the official README; data are organized by statement family and violation setting.',
        'statement_families':{'BS':'Balance Sheet','SI':'Income Statement','CF':'Cash Flow Statement','SE':'Statement of Equity'},
        'data_files':len(data_files), 'data_bytes':sum(p.stat().st_size for p in data_files),
        'data_file_extensions':dict(Counter(p.suffix for p in data_files)),
        'primary_single_rule_markdown_tables':primary_single,
        'multi_rule_ground_truth':truth_counts,
        'multi_rule_ground_truth_entry_total':sum(x['ground_truth_entries'] for x in truth_counts),
        'table_inventory':'table_inventory.json',
        'limitations':[
            'Counts of table variants are not counts of independent companies. Clean and perturbed variants share source financial statements.',
            'Some upstream metadata and Markdown block counts differ from unique ground-truth keys; preserve the original files and validate the join before sampling.',
            'The BS-HARD table file includes unlabelled tables; CF/SI/SE MIXED-100 contain duplicate statement titles, reducing unique ground-truth keys.',
            'The release uses synthetic rule violations on source financial statements. It must not be reported as a dataset of confirmed real-world fraud.',
            'N04 mapping to system rule support, fixed sampling and exclusion logging remain experiment preparation steps; downloading does not establish evaluation eligibility.',
        ],
        'upstream_count_discrepancies':discrepancies,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',choices=['finrule-bench','cfqa'],required=True)
    args = parser.parse_args()
    repo, pinned = SOURCES[args.dataset]
    dest = ROOT/args.dataset
    # Initial discovery used HEAD. Reuse its recorded origin after checking the
    # pinned revision; a fresh directory downloads the exact frozen commit.
    meta = dest/'metadata/commit.json'
    if meta.exists():
        if json.loads(meta.read_text())['sha'] != pinned:
            raise ValueError('Existing dataset revision differs from frozen acquisition')
        revision = json.loads(meta.with_name('commit.json.source.json').read_text())['url'].rsplit('/',1)[1]
    else:
        revision = pinned
    commit,target = github(repo,dest,revision=revision)
    if commit != pinned:
        raise ValueError('Resolved revision differs from frozen acquisition')
    inventory = json.loads((dest/'inventory.json').read_text())['files']
    archive = json.loads((dest/f'{commit}.tar.gz.source.json').read_text())
    summary = {
        'dataset':args.dataset, 'source_url':f'https://github.com/{repo}',
        'readme_url':f'https://github.com/{repo}/blob/{commit}/README.md',
        'revision':commit, 'created_at':datetime.now(timezone.utc).isoformat(),
        'local_snapshot':str(target), 'archive':archive,
        'extracted_files':len(inventory), 'extracted_bytes':sum(x['bytes'] for x in inventory),
        'all_extracted_files_have_sha256':True, 'license':'MIT (see upstream LICENSE)',
        'model_api_calls':0,
    }
    summary.update((cfqa_summary if args.dataset=='cfqa' else finrule_summary)(target,dest))
    save(dest/'summary.json',summary)
    print(json.dumps({'dataset':args.dataset,'commit':commit,'target':str(target),
                      'summary':str(dest/'summary.json'),'status':summary['status']},ensure_ascii=False))


if __name__ == '__main__':
    main()
