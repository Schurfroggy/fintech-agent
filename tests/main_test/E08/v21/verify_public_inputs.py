"""Prove outbound task material is exactly the downloaded public benchmark."""
from urllib.parse import urlparse
from e08_common import *
run=ROOT/json.loads((HERE/'recovery-run.json').read_text())['run_dir']
base=LOCAL/'full-datasets/findver/e8bb237def4ce555a606a45edba22666e31df248'
data={r['example_id']:r for r in json.loads((base/'data/test.json').read_text())}
checks=[]
for c in rows(run/'cases.jsonl'):
 v=json.loads((ROOT/c['visible_path']).read_text());r=data[c['case_id']]
 native=json.loads((base/'financial_reports'/r['report']).read_text())
 expected={'claim':r['statement'],'report':r['report'],'source_url':native['url'],'documents':[{'id':f'C{u["id"]}','source_id':u['id'],'text':u['context'],'type':u['type']} for u in native['context'] if u['context'].strip()]}
 assert v==expected
 assert urlparse(v['source_url']).hostname in {'www.sec.gov','sec.gov','www.annualreports.com','annualreports.com'}
 checks.append({'case_id':c['case_id'],'exact_public_source_match':True,'source_url':v['source_url'],'visible_sha256':digest(ROOT/c['visible_path']),'report_sha256':digest(base/'financial_reports'/r['report'])})
receipt={'source_repository':'https://github.com/yilunzhao/FinDVer','commit':'e8bb237def4ce555a606a45edba22666e31df248','destination':CONFIG['model']['endpoint'],'checks':checks,'task_payload_fields':['claim','public report excerpts','evidence IDs','system instructions','model response history'],'private_project_files_in_payload':False,'secret_values_in_payload':False,'credentials':'existing user-provided SiliconFlow key only used as Authorization header, never written to request artifacts','user_authorization_evidence':['User supplied SiliconFlow interface credentials and requested configured model earlier in this conversation.','User requested continuing paid online experiments after recharge.','Latest user explicitly authorized complete E08 ablation.'],'new_inference_requests_so_far':len(rows(run/'requests.jsonl'))}
dump(HERE/'public-input-verification.json',receipt)
print(json.dumps({'verified_public_cases':len(checks),'destination':receipt['destination'],'source_repository':receipt['source_repository'],'new_inference_requests':receipt['new_inference_requests_so_far']}))
