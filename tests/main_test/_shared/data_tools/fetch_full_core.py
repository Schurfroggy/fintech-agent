"""Acquire complete core benchmark releases without modifying pilot assets."""
import json
import shutil
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from full_data_io import ROOT, digest, fetch, github, save

EXP = ROOT.parent
REPO = EXP.parent
PIN = {'finar':'a75026d0f2302432b7e52463865090f753d02bf6',
       'findver':'e8bb237def4ce555a606a45edba22666e31df248',
       'finverbench':'8aef2f48befdab5c57cc383a521711fe11c2df98'}


def finar():
    dest=ROOT/'finar'
    rev=PIN['finar']
    meta=dest/'metadata/dataset.json'
    fetch(f'https://huggingface.co/api/datasets/SAIFS-AiHub/FinAR-Bench/revision/{rev}?blobs=true',meta)
    info=json.loads(meta.read_text())
    assert info['sha']==rev
    target=dest/rev
    for item in info['siblings']:
        name=item['rfilename']
        old=EXP/'datasets/finar'/rev/name
        proof=old.with_name(old.name+'.source.json')
        reuse=None
        if proof.exists() and digest(old)==json.loads(proof.read_text())['sha256']:
            reuse=old
        fetch(f'https://huggingface.co/datasets/SAIFS-AiHub/FinAR-Bench/resolve/{rev}/{name}?download=true',
              target/name,expected_sha=item.get('lfs',{}).get('sha256'),reuse=reuse)
    for name in ('pdf_data.zip','pdf_extractor_result.zip'):
        out=target/Path(name).stem
        out.mkdir(exist_ok=True)
        with zipfile.ZipFile(target/name) as z:
            assert z.testzip() is None
            for member in z.infolist():
                rel=Path(member.filename)
                if rel.is_absolute() or '..' in rel.parts:
                    raise ValueError('Unsafe ZIP path')
                if member.is_dir():
                    (out/rel).mkdir(parents=True,exist_ok=True)
                else:
                    (out/rel).parent.mkdir(parents=True,exist_ok=True)
                    with z.open(member) as src,(out/rel).open('wb') as dst:
                        shutil.copyfileobj(src,dst)
    files=[{'path':str(p.relative_to(target)),'bytes':p.stat().st_size,'sha256':digest(p)}
           for p in sorted(target.rglob('*')) if p.is_file() and not p.name.endswith('.source.json')]
    save(dest/'inventory.json',{'revision':rev,'files':files})
    pdf_paths=list((target/'pdf_data').rglob('*.pdf'))
    pdf_count=0
    for p in pdf_paths:
        with p.open('rb') as f:
            pdf_count += f.read(5)==b'%PDF-'
    splits={}
    for name in ('dev.txt','test.txt'):
        rows=[json.loads(line) for line in (target/name).read_text().splitlines() if line.strip()]
        splits[name]={'companies':len(rows),'questions':sum(len(r['instances']) for r in rows)}
    save(dest/'summary.json',{'name':'FinAR-Bench','status':'downloaded','revision':rev,
        'source':'https://huggingface.co/datasets/SAIFS-AiHub/FinAR-Bench','experiments':['R00','R01','R02','N03'],
        'pdf_count':pdf_count,'non_pdf_sidecar_count':len(pdf_paths)-pdf_count,'splits':splits,
        'license':info.get('cardData',{}).get('license'),
        'notes':'100 official statement-excerpt PDFs; 100 AppleDouble sidecars excluded from PDF count. N03 requires separate complete annual reports.'})


def repo_data(name,remote):
    dest=ROOT/name
    rev,target=github(remote,dest,PIN[name])
    counts={}
    subsets={}
    metadata_keys={}
    if name=='findver':
        for p in (target/'data').glob('*.json'):
            data=json.loads(p.read_text())
            counts[p.name]=len(data)
            subsets[p.name]=dict(Counter(r['subset'] for r in data))
        reports=list((target/'financial_reports').rglob('*.json'))
        counts['financial_reports']=len(reports)
        counts['author_test_outputs']=len(list((target/'outputs/test_outputs').rglob('*.json')))
        available={p.name for p in reports}
        missing=[]
        for p in (target/'data').glob('*.json'):
            for r in json.loads(p.read_text()):
                if r['report'] not in available:
                    missing.append({'split':p.name,'report':r['report']})
        if missing:
            raise ValueError('Missing referenced financial documents: '+str(missing[:3]))
        notes='All published claims, parsed financial reports and author outputs. Original SEC HTML/XBRL for N03 require accession pairing.'
        experiments=['E00','E01','E02','E03','E04','E06','E08','N03']
    else:
        for p in (target/'data/benchmark').glob('*.json'):
            data=json.loads(p.read_text())
            if isinstance(data,list):
                counts[p.name]=len(data)
            else:
                metadata_keys[p.name]=len(data)
        index=json.loads((target/'results/claude_rounded/sample_index.json').read_text())
        counts['rounded_index_records']=len(index)
        notes='Full published repository with benchmark, rounded rendering, injection metadata and baseline outputs.'
        experiments=['N01','N02']
    save(dest/'summary.json',{'name':name,'status':'downloaded','revision':rev,
         'source':'https://github.com/'+remote,'experiments':experiments,'counts':counts,
         'subsets':subsets,'metadata_key_counts':metadata_keys,'notes':notes})


def classroom():
    src=REPO/'annual-reports-10'
    dest=ROOT/'classroom-originals'
    files=[]
    for p in sorted(src.rglob('*')):
        if not p.is_file() or p.name=='.DS_Store':
            continue
        out=dest/p.relative_to(src)
        out.parent.mkdir(parents=True,exist_ok=True)
        if out.exists() and digest(out)!=digest(p):
            raise ValueError('Existing local source copy differs')
        if not out.exists():shutil.copyfile(p,out)
        files.append({'path':str(out.relative_to(dest)),'original_path':str(p.relative_to(REPO)),
                      'bytes':out.stat().st_size,'sha256':digest(out)})
    save(dest/'inventory.json',{'files':files})
    save(dest/'summary.json',{'name':'课堂原始财报','status':'copied_local','experiments':['N00','E07'],
        'file_count':len(files),'notes':'Local public report package copied byte-for-byte. Issuer/accession matching remains subject to N00 full validation.'})


if __name__=='__main__':
    classroom()
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[pool.submit(finar),pool.submit(repo_data,'findver','yilunzhao/FinDVer'),
              pool.submit(repo_data,'finverbench','SiluPanda/finverification-bench')]
        for job in jobs:job.result()
