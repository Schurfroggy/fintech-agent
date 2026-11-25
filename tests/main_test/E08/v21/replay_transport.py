"""Offline replay only for exact two settled events authorized in repair receipt."""
from e08_common import *
import e08_transport as original

def invoke(run,key,messages,api_key,*,step,deadline):
 for path,h in json.loads((HERE/'recording-code-freeze.json').read_text())['code_sha256'].items():assert digest(ROOT/path)==h,path
 receipt=json.loads((HERE/'recording-recovery.json').read_text())
 replay=[e for e in receipt['replay_events'] if e['case_id']==key['case_id'] and e['arm_id']==key['arm_id'] and e['step']==step]
 if not replay:return original.invoke(run,key,messages,api_key,step=step,deadline=deadline)
 assert len(replay)==1
 e=replay[0]
 current=[r for r in original.history() if r['request_id']==e['request_id']]
 assert current==[e] and e['event_type']=='settled' and e['status']=='completed'
 body=json.loads((run/e['request_path']).read_text())
 assert body==original.make_body(messages,key['arm_id']) and fingerprint(body)==e['input_sha256']
 raw=json.loads((run/e['response_path']).read_text())
 assert original.legacy._checked_usage(raw)==e['usage']
 return raw
