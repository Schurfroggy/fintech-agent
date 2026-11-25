"""E08 full 24-case ablation, separately authorized, old artifacts immutable."""
from pathlib import Path
import sys,json
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'online'))
from online_common import ROOT,LOCAL,STATE,CONFIG,DESIGN,ONLINE_ROOT,append,digest,dump,fingerprint,jsonl,now,rows,git_state,protected_snapshot
from common import environment
REPAIR=LOCAL/'repairs/e01-numeric-v2-20261125'
sys.path.insert(0,str(REPAIR))
import candidate_v2_1 as candidate
PROTOCOL='e08-ablation/2.1'
EXPERIMENT='E08-V21'
ORIGINAL=ONLINE_ROOT/'E01/E01-compact-v4-20261124T174116208360Z'
PRIOR=ONLINE_ROOT/'E01-B1-V21/E01-B1-V21-20261125T014402067478Z'

def verify_frozen(run):
 assert run.parent==ONLINE_ROOT/EXPERIMENT
 m=json.loads((run/'manifest.started.json').read_text())
 before=json.loads((HERE/'before.json').read_text())
 assert git_state()==before['git'] and protected_snapshot()==before['protected']
 assert digest(STATE)==before['files'][str(STATE.relative_to(ROOT))]
 for section in ('code_sha256','input_sha256','prior_ledgers'):
  for path,h in m[section].items(): assert digest(ROOT/path)==h,path
 return m

def aggregate(scores):
 # Same independent metric definitions, with E-F3 rather than E-F1.
 proxy=[dict(s,arm_id='E-F1' if s['arm_id']=='E-F3' else s['arm_id']) for s in scores]
 return [dict(g,arm_id='E-F3' if g['arm_id']=='E-F1' else g['arm_id']) for g in candidate.aggregate(proxy)]
