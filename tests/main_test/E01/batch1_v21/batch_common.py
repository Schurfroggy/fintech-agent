"""User-authorized batch-1 retest only; original run/state stays immutable."""
from pathlib import Path
import sys
import json
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "online"))
from online_common import (ROOT, LOCAL, STATE, CONFIG, DESIGN, ONLINE_ROOT, append, digest, dump,
                           fingerprint, jsonl, now, rows, git_state, protected_snapshot)
from common import environment
REPAIR = LOCAL / "repairs/e01-numeric-v2-20261125"
sys.path.insert(0, str(REPAIR))
import candidate_v2_1 as candidate
PROTOCOL = "e01-batch1-retest/2.1"
EXPERIMENT = "E01-B1-V21"
ORIGINAL = ONLINE_ROOT / "E01/E01-compact-v4-20261124T174116208360Z"


def verify_frozen(run):
    assert run.parent == ONLINE_ROOT / EXPERIMENT
    m = json.loads((run / "manifest.started.json").read_text())
    before = json.loads((HERE / "before.json").read_text())
    assert git_state() == before["git"] and protected_snapshot() == before["protected"]
    assert digest(STATE) == before["files"][str(STATE.relative_to(ROOT))]
    for section in ("code_sha256", "input_sha256", "prior_ledgers"):
        for path, h in m[section].items():
            assert digest(ROOT / path) == h, path
    return m
