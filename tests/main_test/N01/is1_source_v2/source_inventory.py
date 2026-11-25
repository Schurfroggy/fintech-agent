"""Select original annual filings by identity and duration, never by residual."""
import hashlib
import json
from datetime import date
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
UP=ROOT/'local-experiments/full-datasets/finverbench/8aef2f48befdab5c57cc383a521711fe11c2df98'
RUN=ROOT/'local-experiments/runs/compact-v4/N01/N01-compact-v4-20261124T162328385361Z'

def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,obj):
    with p.open('x') as f:json.dump(obj,f,ensure_ascii=False,indent=2)

def main():
    companies={}
    for case in map(json.loads,(RUN/'cases.jsonl').read_text().splitlines()):
        vis=read(ROOT/case['visible_path'])
        companies[(vis['company'],vis['period'])]=True
    processed={read(p)['metadata']['entity_name']:p.stem for p in (UP/'data/processed').glob('*.json')}
    rows=[]
    for company,fy in sorted(companies):
        ticker=processed[company];p=UP/'data/raw'/f'{ticker}.json';raw=read(p)
        gaap=raw['facts']['us-gaap'];candidates=[]
        for concept in ('NetIncomeLoss','ProfitLoss','IncomeLossFromContinuingOperations'):
            for f in gaap.get(concept,{}).get('units',{}).get('USD',[]):
                if f.get('fy')!=int(fy[2:]) or f.get('fp')!='FY' or f.get('form')!='10-K':continue
                if not f.get('start') or not f.get('end'):continue
                days=(date.fromisoformat(f['end'])-date.fromisoformat(f['start'])).days+1
                if 300<=days<=400:candidates.append(f)
        row=dict(company=company,period=fy,ticker=ticker,cik=raw['cik'],raw_path=str(p.relative_to(ROOT)),raw_sha256=sha(p))
        if not candidates:
            row.update(status='review',reason='no annual anchor')
        else:
            end=max(f['end'] for f in candidates)
            options=[f for f in candidates if f['end']==end]
            periods={(f['start'],f['end']) for f in options}
            if len(periods)!=1:row.update(status='review',reason='ambiguous annual duration')
            else:
                f=min(options,key=lambda x:(x['filed'],x['accn']))
                acc=f['accn'];cik=int(raw['cik'])
                row.update(status='candidate',start=f['start'],end=f['end'],accession=acc,filed=f['filed'],
                    index_url=f'https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace("-","")}/{acc}-index.htm')
        rows.append(row)
    write(HERE/'inventory.json',rows)
    print(json.dumps(rows,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
