"""Acquire the LEDGER OCR/KPI splits and inspect the gated FinMR benchmark."""
import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq

from full_data_io import ROOT, digest, fetch, save

DATASETS = {
    'ledger': 'artefactory/ledger-long-context-multi-kpi',
    'finmr': 'TheFinAI/en-finmr',
}


def metadata(name):
    repo = DATASETS[name]
    path = ROOT / name / 'metadata/repository.json'
    url = f'https://huggingface.co/api/datasets/{repo}?blobs=true'
    if not path.exists():
        fetch(url, path)
    receipt = path.with_name(path.name + '.source.json')
    if not receipt.exists():
        save(receipt, {'url': url, 'sha256': digest(path), 'bytes': path.stat().st_size,
                       'retrieved_at': datetime.now(timezone.utc).isoformat(),
                       'retrieval_method': 'public curl request; no authorization header'})
    return json.loads(path.read_text())


def acquire(name, meta, item):
    revision = meta['sha']
    path = ROOT / name / revision / item['rfilename']
    url = f"https://huggingface.co/datasets/{DATASETS[name]}/resolve/{revision}/{item['rfilename']}?download=true"
    fetch(url, path, expected_sha=item.get('lfs', {}).get('sha256'), timeout=1800)
    if path.stat().st_size != item['size']:
        raise ValueError('Repository byte size differs: ' + str(path))
    if not item.get('lfs'):
        data = path.read_bytes()
        gitsha = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
        if gitsha != item['blobId']:
            raise ValueError('Git object differs: ' + str(path))
    return {'path': str(path.relative_to(ROOT)), 'bytes': path.stat().st_size, 'sha256': digest(path)}


def verify_ledger(path):
    parquet = pq.ParquetFile(path)
    expected = {'ticker', 'exchange', 'year', 'company_name', 'mmd_text'}
    if not expected <= set(parquet.schema_arrow.names):
        raise ValueError('Required OCR and report metadata columns missing')
    report_keys, issuers, tickers, company_names, years = set(), set(), set(), set(), set()
    rows = empty_ocr = page_delimiters = 0
    text_characters = 0
    for batch in parquet.iter_batches(batch_size=16, columns=sorted(expected)):
        for row in batch.to_pylist():
            rows += 1
            text = row['mmd_text']
            empty_ocr += not bool(text and text.strip())
            text_characters += len(text or '')
            page_delimiters += (text or '').count('<--- Page Split --->')
            issuers.add((row['ticker'], row['exchange']))
            tickers.add(row['ticker'])
            company_names.add(row['company_name'])
            years.add(row['year'])
            report_keys.add((row['ticker'], row['exchange'], row['year']))
    return {'rows': rows, 'unique_report_keys': len(report_keys), 'unique_issuer_keys': len(issuers),
            'issuer_key_definition': ['ticker', 'exchange'], 'unique_tickers': len(tickers),
            'unique_company_names': len(company_names), 'min_year': min(years), 'max_year': max(years),
            'empty_ocr_rows': empty_ocr, 'page_delimiters': page_delimiters,
            'ocr_characters': text_characters, 'columns': parquet.schema_arrow.names}


def ledger():
    name = 'ledger'
    meta = metadata(name)
    entries = [x for x in meta['siblings'] if x['rfilename'].endswith('.parquet') or x['rfilename'] == 'README.md']
    with ThreadPoolExecutor(max_workers=2) as pool:
        files = list(pool.map(lambda item: acquire(name, meta, item), entries))
    splits = {}
    for item in entries:
        if item['rfilename'].endswith('.parquet'):
            split = item['rfilename'].split('/')[0]
            splits[split] = verify_ledger(ROOT / name / meta['sha'] / item['rfilename'])
    if splits['eval']['rows'] != 494 or splits['no_eval']['rows'] != 4505:
        raise ValueError('Row counts differ from the frozen dataset card')
    save(ROOT/name/'summary.json', {
        'dataset': DATASETS[name], 'revision': meta['sha'], 'license': meta['cardData'].get('license'),
        'status': 'complete_for_planned_text_ocr_kpi_experiments', 'experiments': ['R03','R04'],
        'source_url': 'https://huggingface.co/datasets/'+DATASETS[name],
        'files': files, 'source_asset_count': len(files),
        'parquet_bytes': sum(f['bytes'] for f in files if f['path'].endswith('.parquet')),
        'data_bytes': sum(f['bytes'] for f in files), 'splits': splits,
        'scope': 'Both official parquet splits include the publisher-provided page-delimited OCR in mmd_text and all 31 KPI columns.',
        'not_downloaded': ['Separate .mmd copies of the same OCR text', 'eval page-level JPEG images'],
        'limitations': ['KPI unit/currency/period eligibility must be checked before scoring; publisher card says millions while examples contain large unscaled values.']})


def finmr():
    name = 'finmr'
    meta = metadata(name)
    files = []
    for item in meta['siblings']:
        if item['rfilename'] == 'README.md':
            files.append(acquire(name,meta,item))
    if not meta.get('gated'):
        files.extend(acquire(name, meta, item) for item in meta['siblings'] if item['rfilename'].endswith('.parquet'))
        rows = sum(pq.ParquetFile(ROOT/f['path']).metadata.num_rows for f in files if f['path'].endswith('.parquet'))
        result = {'status':'downloaded','actual_rows':rows}
    else:
        item = next(x for x in meta['siblings'] if x['rfilename'].endswith('.parquet'))
        url = f"https://huggingface.co/datasets/{DATASETS[name]}/resolve/{meta['sha']}/{item['rfilename']}"
        response = ROOT/name/'metadata/unauthenticated_access_response.txt'
        probe = subprocess.run(['curl','-q','-sSL','--max-time','90','-o',str(response),'-w','%{http_code}',url],
                               text=True,capture_output=True,check=True)
        code = int(probe.stdout)
        save(ROOT/name/'metadata/access_check.json', {'url':url,'http_status':code,
            'checked_at':datetime.now(timezone.utc).isoformat(),'authentication':'none',
            'body_sha256':digest(response)})
        result = {'status':'access_required','http_status':code,'actual_rows':0,
                  'declared_test_rows':332,'declared_parquet_bytes':item['size'],
                  'gated_mode':meta['gated'], 'required_fields':meta['cardData'].get('extra_gated_fields'),
                  'access_page':'https://huggingface.co/datasets/'+DATASETS[name],
                  'limitations':['Parquet contents are unavailable until the user obtains access; no gated terms were accepted or credentials used.']}
    save(ROOT/name/'summary.json', {'dataset':DATASETS[name],'revision':meta['sha'],
        'license':meta['cardData'].get('license'),'experiments':['N05'],'files':files,
        'source_asset_count':len(files),'data_bytes':sum(f['bytes'] for f in files),**result})


if __name__ == '__main__':
    # Gated access status is checked independently before the larger OCR download.
    finmr()
    ledger()
