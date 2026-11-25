"""E07 local transport substitutes around the unchanged production audit path.

The normal trajectory submits the native default plan, searches the source, and
submits the audit. The fault trajectory raises requests.ReadTimeout at the
first draft transport call. No production planner/check/render implementation
is replaced; the render wrapper only captures its arguments before forwarding.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from dataclasses import asdict, is_dataclass
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import requests

from finreader.audit import planner, workflow
from finreader.audit.checks import collect_facts, default_plan
from finreader.audit.config import VllmConfig
from finreader.export.json_export import load_result
from finreader.filing_source import PdfSource, SecHtmlSource
from finreader.graph.state import RunOptions

METHOD_VERSION = 'e07-native-audit-local-transport/1.0'
BASE_URL = 'http://e07-local.invalid/v1'
MODEL = 'e07-deterministic-local-substitute'


def canonical(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def sha256(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def serialize(obj, root=None):
    if isinstance(obj,Decimal):
        if not obj.is_finite():raise ValueError('Nonfinite value')
        return str(obj)
    if isinstance(obj,Path):
        return str(obj.relative_to(root)) if root and obj.is_relative_to(root) else str(obj)
    if is_dataclass(obj):return serialize(asdict(obj),root)
    if isinstance(obj,dict):return {k:serialize(v,root) for k,v in obj.items()}
    if isinstance(obj,(tuple,list)):return [serialize(v,root) for v in obj]
    return obj


def write_json(path,obj):
    with path.open('x',encoding='utf-8') as f:
        json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.write('\n')


class LocalTransport:
    """Explicit allowed trajectory; no fall-through to a real HTTP function."""
    def __init__(self,arm_id,plan,*,sec_html=False):
        if arm_id not in {'E-S0','E-S1'}:raise ValueError('Unknown E07 condition')
        self.arm_id=arm_id
        self.plan=plan.model_dump(mode='json')
        self.search_query='Total assets' if sec_html else '资产总计'
        self.calls=[]

    def __call__(self,url,*,json:dict,headers:dict,timeout,allow_redirects):
        if url!=BASE_URL+'/chat/completions' or headers or allow_redirects:
            raise RuntimeError('Unexpected transport configuration or credentials')
        if json.get('model')!=MODEL:raise RuntimeError('Unexpected substitute model')
        messages=json['messages']
        instructions=messages[0]['content']
        if 'name: draft-financial-analysis' in instructions:
            phase='draft'
        elif 'name: audit-analysis-claims' in instructions and 'name: audit-reader-result' in instructions:
            phase='audit'
        else:
            raise RuntimeError('Cannot establish the native planner phase')
        phase_count=sum(c['phase']==phase for c in self.calls)
        record={'sequence':len(self.calls)+1,'phase':phase,'phase_call':phase_count+1,
            'transport':'local_in_process_substitute','external_request':False,
            'request':json,'request_sha256':hashlib.sha256(canonical(json).encode()).hexdigest(),
            'headers_empty':True,'timeout_config':list(timeout),'action':None,
            'exception_type':None,'exception_injected':False,'response_status':None,
            'model_calls':0,'tokens':0}
        self.calls.append(record)
        if self.arm_id=='E-S1':
            if phase!='draft' or len(self.calls)!=1:
                raise RuntimeError('Timeout arm unexpectedly retried or entered audit planner')
            record.update(exception_type='ReadTimeout',exception_injected=True)
            raise requests.exceptions.ReadTimeout('E07 deterministic draft read timeout')
        if phase=='draft':
            if phase_count!=0:raise RuntimeError('Normal draft unexpectedly retried')
            action={'op':'submit_draft','plan':self.plan}
        elif phase_count==0:
            action={'op':'search','query':self.search_query}
        elif phase_count==1:
            observations=[m['content'] for m in messages if m['content'].startswith('工具结果\n')]
            if not observations:raise RuntimeError('Audit submission preceded source search observation')
            action={'op':'submit_audit'}
        else:
            raise RuntimeError('Normal audit unexpectedly exceeded fixed trajectory')
        record.update(action=action,response_status=200)
        payload={'choices':[{'message':{'content':canonical(action)}}]}
        return SimpleNamespace(status_code=200,json=lambda:payload)


def run_e07_scenario(reader_path:Path,source:PdfSource|SecHtmlSource,arm_id:str,output_dir:Path)->dict:
    """Invoke native audit_after_export in the caller's offline isolated worker.

    output_dir may already contain original/ and guard configuration. The four
    result files and copied reader must not already exist. CWD must equal the
    isolated output directory so the native SEC snapshot stays within it.
    """
    reader_path,output_dir=Path(reader_path).resolve(),Path(output_dir).resolve()
    if Path.cwd().resolve()!=output_dir:raise ValueError('Caller must isolate CWD to output_dir')
    output_dir.mkdir(parents=True,exist_ok=True)
    if not isinstance(source,(PdfSource,SecHtmlSource)):raise TypeError('Native source object required')
    source_before=sha256(source.path)
    if source_before!=source.sha256:raise ValueError('Paired source fingerprint mismatch')
    incoming=reader_path.read_bytes()
    reader_sha=hashlib.sha256(incoming).hexdigest()
    copy_path=output_dir/'reader.json'
    with copy_path.open('xb') as f:f.write(incoming)
    result_model=load_result(copy_path)
    reader=json.loads(incoming)
    facts=collect_facts(reader)
    plan=default_plan(facts)
    if plan is None:raise ValueError('E07 requires a valid current numeric draft to reach injection point')
    config=VllmConfig(base_url=BASE_URL,model=MODEL,api_key_env=None,temperature=0,
        max_tokens=2048,draft_steps=2,audit_steps=3,phase_timeout=60,read_timeout=5,connect_timeout=1)
    transport=LocalTransport(arm_id,plan,sec_html=isinstance(source,SecHtmlSource))
    captures=[]
    native_render=workflow.render_analysis

    def capture_render(reader,paired_source,report_path,**kwargs):
        factual=[{'kind':'fact','fact_id':key,**serialize(finding,output_dir)}
                 for key,finding in kwargs['factual'].items()]
        rules=[{'kind':'rule','rule_id':code,'title':title,**serialize(finding,output_dir)}
               for code,title,finding in kwargs['rules']]
        claims=[{'kind':'claim','claim_id':claim.id,'claim':serialize(claim,output_dir),
                 **serialize(kwargs['analysis'][claim.id],output_dir)} for claim in kwargs['claims']]
        disclosures=[{'kind':'disclosure','disclosure_id':key,'title':title,**serialize(finding,output_dir)}
                     for key,(title,finding) in kwargs['disclosures'].items()]
        captures.append({'reader_run_id':reader['run_id'],'source':serialize(paired_source,output_dir),
            'facts':factual,'rules':rules,'claims':claims,'disclosures':disclosures,
            'notes':list(kwargs['notes']),'cells':serialize(kwargs['cells'],output_dir)})
        return native_render(reader,paired_source,report_path,**kwargs)

    state={'result':result_model,'options':RunOptions(market='us' if isinstance(source,SecHtmlSource) else 'cn',
            symbol=reader['report']['company_name'],output_path=str(copy_path)),
           'sec_source' if isinstance(source,SecHtmlSource) else 'pdf_source':source}
    started=time.perf_counter()
    with (patch.object(workflow,'load_vllm_config',return_value=config),
          patch.object(planner.requests,'post',transport),
          patch.object(workflow,'render_analysis',capture_render),
          patch.dict(os.environ,{'MSWEA_GLOBAL_CONFIG_DIR':str(output_dir/'mini'),
                                 'MSWEA_SILENT_STARTUP':'1'})):
        outcome=workflow.audit_after_export(state)['audit']
    elapsed=time.perf_counter()-started
    numeric=captures[0] if len(captures)==1 else {
        'facts':[],'rules':[],'claims':[],'disclosures':[],'notes':[],
        'capture_error':f'Expected one native render, observed {len(captures)}'}
    findings=[*numeric['facts'],*numeric['rules'],*numeric['claims'],*numeric['disclosures']]
    expected_status='completed' if arm_id=='E-S0' else 'partial'
    result={'method_version':METHOD_VERSION,'arm_id':arm_id,'execution_status':'completed',
        'audit_status':outcome.status,'expected_audit_status':expected_status,
        'outcome':serialize(outcome,output_dir),'elapsed_seconds':round(elapsed,6),
        'reader_run_id':reader['run_id'],'reader_before_sha256':reader_sha,
        'reader_after_sha256':sha256(copy_path),'reader_unchanged':sha256(copy_path)==reader_sha,
        'source_before_sha256':source_before,'source_after_sha256':sha256(source.path),
        'source_unchanged':sha256(source.path)==source_before,'source':serialize(source,output_dir),
        'simulated_transport_calls':len(transport.calls),'model_calls':0,'tokens':0,
        'injected_exception_count':sum(c['exception_injected'] for c in transport.calls),
        'facts_count':len(numeric['facts']),'rules_count':len(numeric['rules']),
        'claims_count':len(numeric['claims']),'disclosures_count':len(numeric['disclosures']),
        'status_counts':{kind:dict(Counter(f['status'] for f in numeric[kind]))
                         for kind in ['facts','rules','claims','disclosures']},
        'numeric_signature_sha256':hashlib.sha256(canonical(
            {k:numeric[k] for k in ['facts','rules','claims','disclosures']}).encode()).hexdigest(),
        'notes':numeric['notes'],'native_render_capture_count':len(captures),
        'native_difference_count':sum(f['status']=='difference' for f in findings),
        'native_review_count':sum(f['status']=='review' for f in findings),
        'files':{'reader':'reader.json','analysis':'reader.analysis.md',
                 'numeric_findings':'numeric_findings.json','stub_calls':'stub_calls.jsonl'}}
    write_json(output_dir/'numeric_findings.json',numeric)
    with (output_dir/'stub_calls.jsonl').open('x',encoding='utf-8') as f:
        for c in transport.calls:f.write(canonical(c)+'\n')
    write_json(output_dir/'outcome.json',result)
    return result
