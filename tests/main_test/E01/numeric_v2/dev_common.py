"""Development-only authorization; preserve E01 paused state byte-for-byte."""
from pathlib import Path
import json
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "compact-v4/online"))
from online_common import (ROOT, LOCAL, PLAN, STATE, CONFIG, DESIGN, ONLINE_ROOT, append, digest, dump,
                           fingerprint, jsonl, now, rows, git_state, protected_snapshot)
from common import environment
PROTOCOL = "e01-numeric-repair/2.0"
EXPERIMENT = "E-DEV-V2"
DATA = LOCAL / "full-datasets/findver/e8bb237def4ce555a606a45edba22666e31df248"


def verify_frozen(run):
    assert run.parent == ONLINE_ROOT / EXPERIMENT
    m = json.loads((run / "manifest.started.json").read_text())
    before = json.loads((HERE / "before.json").read_text())
    assert git_state() == before["git"] and protected_snapshot() == before["protected"]
    assert digest(STATE) == before["files"][str(STATE.relative_to(ROOT))]
    assert json.loads(STATE.read_text())["status"] == "needs_review"
    for section in ("code_sha256", "input_sha256", "prior_ledgers"):
        for path, h in m[section].items():
            assert digest(ROOT / path) == h, path
    return m
