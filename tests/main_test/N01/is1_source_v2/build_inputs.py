"""Freeze source-reconstructed controls and new synthetic tests, never old data."""
from copy import deepcopy
from decimal import Decimal as D,ROUND_HALF_UP
import json
from source_inventory import HERE,ROOT,read,write,sha
from source_policy import PROTOCOL
from source_adapter import recover_source,make_input


def main():
    out=HERE/'freeze';out.mkdir(exist_ok=False)
    write(out/'protocol.json',PROTOCOL)
    sources=[recover_source(row) for row in read(HERE/'primary-filings.json')]
    write(out/'sources.json',sources)
    index=[];references=[]
    def add(source,kind,submitted,expected,has_injected_error,detail=None):
        cid=f'{source["ticker"]}-{kind}'
        path=out/'inputs'/f'{cid}.json';path.parent.mkdir(exist_ok=True)
        write(path,submitted)
        index.append(dict(case_id=cid,ticker=source['ticker'],relation_id=source['relation_id'],input_path=str(path.relative_to(ROOT)),input_sha256=sha(path)))
        references.append(dict(case_id=cid,kind=kind,expected_status=expected,has_injected_error=has_injected_error,detail=detail))
    for source in sources:
        base=make_input(source)
        add(source,'source-control',base,'verified',False)
        for key,op in base['operands'].items():
            delta=max(D(10),(abs(D(op['value_million']))/10).quantize(D(1),rounding=ROUND_HALF_UP))
            for sign,label in [(1,'plus'),(-1,'minus')]:
                changed=deepcopy(base);changed['operands'][key]['value_million']=str(D(op['value_million'])+sign*delta)
                add(source,f'single-{key}-{label}',changed,'difference',True,dict(target=key,delta_million=str(sign*delta)))
        changed=deepcopy(base)
        for key in ['net_income','income_before_tax']:
            changed['operands'][key]['value_million']=str(D(changed['operands'][key]['value_million'])+100)
        add(source,'compensated-challenge',changed,'verified',True,dict(targets=['net_income','income_before_tax'],delta_million='100',reason='Identity alone cannot detect an offsetting pair; report as known misses, not as successes.'))
        changed=deepcopy(base);changed['operands']['net_income']['period_start']=source['period_end']
        add(source,'period-mismatch',changed,'review',True)
        changed=deepcopy(base);changed['operands']['net_income']['scope']='parent_attribution'
        add(source,'scope-mismatch',changed,'review',True)
    write(out/'cases.json',index);write(out/'references.json',references)
    code=[HERE/n for n in ['source_policy.py','source_adapter.py','build_inputs.py','source_inventory.py']]
    code.append(ROOT/'src/finreader/audit/checks.py')
    write(out/'manifest.json',dict(case_count=len(index),company_count=len(sources),
        code_sha256={str(p.relative_to(ROOT)):sha(p) for p in code},
        data_sha256={str(p.relative_to(ROOT)):sha(p) for p in out.rglob('*.json')},
        source_excerpt_sha256={s['source_excerpt']:s['source_excerpt_sha256'] for s in sources},
        source_raw_sha256={s['raw_path']:s['raw_sha256'] for s in sources}))
    print(json.dumps(dict(companies=len(sources),cases=len(index),
        review_sources=[dict(ticker=s['ticker'],blockers=s['blockers']) for s in sources if s['blockers']]),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
