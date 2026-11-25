from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from batch_common import *
HERE = Path(__file__).resolve().parent
def verify_frozen(run):
    m=json.loads((run/'manifest.started.json').read_text())
    before=json.loads((HERE.parent/'before.json').read_text())
    assert git_state()==before['git'] and protected_snapshot()==before['protected']
    assert digest(STATE)==before['files'][str(STATE.relative_to(ROOT))]
    for section in ('code_sha256','input_sha256','prior_ledgers'):
        for path,h in m[section].items(): assert digest(ROOT/path)==h,path
    return m
