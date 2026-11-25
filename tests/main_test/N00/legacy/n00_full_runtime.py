"""One offline N00 case: real Reader, shared evidence, and deterministic audit arms."""
import argparse
import dataclasses
import importlib.util
import json
import os
import runpy
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

EXP = Path(__file__).resolve().parents[1]
ROOT = EXP.parent
PACK = ROOT / 'annual-reports-10'
VENDOR = ROOT / 'vendor/finreporting/CN/export_three_statements_excel_cn.py'


def isolate(work):
    """Block credentials/network and writes outside this case's isolated directory."""
    work = work.resolve()
    os.chdir(work)
    temp = work/'tmp'
    temp.mkdir(exist_ok=True)
    tempfile.tempdir = str(temp)
    sys.dont_write_bytecode = True
    allowed = {'PATH','LANG','LC_ALL','LC_CTYPE','__CF_USER_TEXT_ENCODING'}
    for key in tuple(os.environ):
        if key not in allowed:
            del os.environ[key]
    os.environ.update(TMPDIR=str(temp), XDG_CACHE_HOME=str(temp), MPLCONFIGDIR=str(temp/'mpl'),
                      PYTHONDONTWRITEBYTECODE='1', TZ='UTC', FINREADER_USE_LLM='off',
                      LANGSMITH_TRACING='false', LANGCHAIN_TRACING_V2='false')
    events = []

    def in_work(path):
        if isinstance(path, int) or path is None:
            return True
        return Path(os.fsdecode(path)).resolve().is_relative_to(work)

    def guard(event, args):
        if event in {'socket.connect','socket.getaddrinfo','socket.sendto','socket.sendmsg','socket.gethostbyname'}:
            events.append({'event':event})
            raise PermissionError('N00 offline network guard')
        if event == 'open' and not isinstance(args[0], int):
            p, mode, flags = args
            if Path(os.fsdecode(p)).name == '.env':
                events.append({'event':'credential_file_blocked'})
                raise PermissionError('N00 prohibits .env access')
            writing = bool(flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND))
            if writing and not in_work(p):
                events.append({'event':'write_outside_case_blocked', 'path':str(p)})
                raise PermissionError('N00 write outside case directory')
        if event in {'os.mkdir','os.remove','os.rmdir','os.chmod','os.utime'} and not in_work(args[0]):
            events.append({'event':event, 'path':str(args[0])})
            raise PermissionError('N00 mutation outside case directory')
        if event in {'os.rename','os.link','os.symlink'} and any(not in_work(p) for p in args[:2]):
            events.append({'event':event})
            raise PermissionError('N00 link/rename outside case directory')
    sys.addaudithook(guard)
    sys.path.insert(0,str(ROOT/'src'))
    return events


def read_cn(case, work):
    from finreader.adapters import finreporting
    from finreader.concepts import load_taxonomy
    from finreader.config import Settings
    from finreader.graph.nodes import ReaderNodes
    from finreader.graph.state import GraphDeps, RunOptions

    def offline_vendor(cmd, *, timeout, **kwargs):
        if Path(cmd[1]) != VENDOR or '--pdf' not in cmd or '--llm-verify' in cmd:
            raise ValueError('Unexpected vendor command')
        argv = [sys.executable,'-B',str(Path(__file__).resolve()),'--vendor',
                *cmd[2:],'--as-of-date',f"{case['fiscal_year']+1}-01-01"]
        cp = subprocess.run(argv,cwd=work,timeout=timeout,capture_output=True,text=True)
        (work/'extractor.stdout.log').write_text(cp.stdout)
        (work/'extractor.stderr.log').write_text(cp.stderr)
        return cp

    options = RunOptions(market='cn',symbol=case['symbol'],pdf=str(ROOT/case['pdf']),
                         output_path=str(work/'reader.json'))
    state = {'run_id':case['run_id']+'-'+case['case_id'],'options':options}
    nodes = ReaderNodes(GraphDeps(Settings(_env_file=None,use_llm='off'),load_taxonomy()))
    with patch.object(finreporting,'subprocess',SimpleNamespace(run=offline_vendor)):
        state.update(nodes.load_finreporting(state))
    if state.get('error'):
        raise RuntimeError(state['error'])
    state.update(nodes.validate(state))
    state.update(nodes.export_result(state))
    return state['pdf_source']


def read_us(case, work):
    from finreader.config import Settings
    from finreader.graph import builder
    from finreader.graph.state import RunOptions

    spec = importlib.util.spec_from_file_location('n00_packaged_us_reader',PACK/'read_us_report.py')
    classroom = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(classroom)
    sources = []

    def reader_only(argv, *, sec_source):
        options = RunOptions(market='us',symbol=argv[1],cik=argv[argv.index('--cik')+1],
                             output_path=argv[argv.index('--out')+1])
        state = builder.run_reader(options.symbol,options=options,sec_source=sec_source,
                                   settings=Settings(_env_file=None,use_llm='off'))
        if state.get('result') is None or state.get('error'):
            raise RuntimeError(state.get('error') or 'Reader missing result')
        sources.append(sec_source)
        return 0

    with (patch.object(classroom,'finreader_main',reader_only),
          patch.object(builder,'audit_after_export',lambda state:{}),
          patch.object(sys,'argv',['read_us_report.py',case['symbol'],'--out',str(work/'reader.json')])):
        classroom.main()
    return sources[0]


def dump(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False,default=str)+'\n')


def main():
    if len(sys.argv)>1 and sys.argv[1]=='--vendor':
        if not Path.cwd().is_relative_to(EXP/'work') or '--pdf' not in sys.argv or '--llm-verify' in sys.argv:
            raise ValueError('Only local PDF vendor entry permitted')
        events=isolate(Path.cwd())
        sys.path.insert(0,str(VENDOR.parent))
        sys.argv=[str(VENDOR),*sys.argv[2:]]
        try:
            runpy.run_path(str(VENDOR),run_name='__main__')
        finally:
            dump(Path.cwd()/'vendor_guard.json',{'events':events})
        return
    parser=argparse.ArgumentParser()
    parser.add_argument('--case',type=Path,required=True)
    parser.add_argument('--work',type=Path,required=True)
    args=parser.parse_args()
    case=json.loads(args.case.read_text())
    work=args.work.resolve()
    if not work.is_relative_to(EXP/'work') or work.exists():
        raise ValueError('A new independent work directory is required')
    work.mkdir(parents=True)
    events=isolate(work)
    started=time.perf_counter()
    try:
        source=read_cn(case,work) if case['market']=='CN' else read_us(case,work)
        reader_elapsed=time.perf_counter()-started
        reader=json.loads((work/'reader.json').read_text())
        from finreader.export.json_export import validate_file
        schema_errors=validate_file(work/'reader.json',ROOT/'schemas/reader_output.schema.json')
        if schema_errors:
            raise ValueError('Reader schema validation failed: '+str(schema_errors))
        if any(reader['llm_usage'].get(k,0) for k in ('calls','prompt_tokens','completion_tokens')):
            raise ValueError('Non-zero Reader model usage')
        from n00_full_methods import run_n00_conditions
        result=run_n00_conditions(reader,source)
        dump(work/'methods.json',result)
        dump(work/'source.json',dataclasses.asdict(source))
        dump(work/'runtime.json',{'status':'completed','reader_seconds':reader_elapsed,
              'total_seconds':time.perf_counter()-started,'schema_errors':schema_errors,
              'network_or_write_guard_events':events,'llm_usage':reader['llm_usage']})
    except Exception as exc:
        import traceback
        dump(work/'runtime.json',{'status':'failed','error_type':type(exc).__name__,'error':str(exc),
              'traceback':traceback.format_exc(),'total_seconds':time.perf_counter()-started,
              'network_or_write_guard_events':events})
        raise


if __name__=='__main__':
    main()
