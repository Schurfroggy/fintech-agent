"""Run one E07 scenario in a process with no network or out-of-directory writes."""
import argparse
import json
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

from n00_full_runtime import isolate
from run_common import EXP, ROOT, hash_file


def dump(path,value):
    with path.open('x',encoding='utf-8') as f:
        json.dump(value,f,ensure_ascii=False,allow_nan=False,indent=2,default=str)
        f.write('\n')


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--case',type=Path,required=True)
    p.add_argument('--arm',choices=['E-S0','E-S1'],required=True)
    p.add_argument('--work',type=Path,required=True)
    args=p.parse_args()
    case=json.loads(args.case.read_text())
    work=args.work.resolve()
    if work.exists() or not work.is_relative_to(EXP/'work'):
        raise ValueError('A new isolated scenario directory is required')
    work.mkdir(parents=True)
    events=isolate(work)
    os.environ.update(MSWEA_GLOBAL_CONFIG_DIR=str(work/'tmp/mini'),MSWEA_SILENT_STARTUP='1')
    started=time.perf_counter()
    status='failed'
    error=None
    try:
        from finreader.filing_source import PdfSource,SecHtmlSource
        originals=work/'original'
        originals.mkdir()
        copied={}
        for source in case['sources']:
            path=ROOT/source['path']
            if hash_file(path)!=source['sha256']:
                raise ValueError('Original source differs from frozen identity')
            target=originals/path.name
            shutil.copyfile(path,target)
            copied[source['role']]=target
        reader=ROOT/case['reader_path']
        if hash_file(reader)!=case['reader_sha256']:
            raise ValueError('Accepted N00 Reader bytes changed')
        meta=dict(case['source_metadata'])
        meta['path']=copied['pdf' if case['market']=='CN' else 'html']
        source=PdfSource(**meta) if case['market']=='CN' else SecHtmlSource(**meta)
        if hash_file(source.path)!=source.sha256:
            raise ValueError('Audit source differs from the original identity')
        dump(work/'input_source.json',meta)
        from e07_full_methods import run_e07_scenario
        run_e07_scenario(reader,source,args.arm,work)
        status='completed'
    except Exception as exc:
        error={'type':type(exc).__name__,'message':str(exc),'traceback':traceback.format_exc()}
    dump(work/'runtime.json',{'execution_status':status,'scenario_run_id':case['scenario_ids'][args.arm],
        'case_id':case['case_id'],'arm_id':args.arm,'elapsed_seconds':time.perf_counter()-started,
        'guard_events':events,'external_network_calls':0,'external_model_calls':0,'tokens':0,'error':error})
    if status!='completed' or events:
        raise SystemExit(1)


if __name__=='__main__':
    main()
