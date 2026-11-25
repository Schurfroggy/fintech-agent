"""Same retrieval and source-opening policy; new numeric protocol only."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "compact-v4/online"))
import online_common
import methods as old_methods
import contract_v2 as contract
retrieval, wire = old_methods.retrieval, old_methods.old
open_ids = old_methods.open_ids


def instruction(kind):
    return contract.FINAL if kind == "numeric" else wire.FINAL


def initial(visible, arm, kind):
    if arm == "E-F1":
        ids = [d["id"] for d in retrieval.ranked(visible)[:5]]
        return [{"role": "system", "content": wire.SYSTEM}, {"role": "user", "content": retrieval.prefix(visible)+"\n\n"+retrieval.evidence(visible, ids)+"\n\n"+instruction(kind)}], ids
    assert arm == "E-A1"
    return old_methods.initial(visible, arm, kind)


def next_messages(visible, messages, reply, opened, shown, kind, catalogue, final):
    content = "New full source material\n\n"+retrieval.evidence(visible, opened)+"\n\n"+instruction(kind)
    if not final:
        remaining = [i for i in catalogue if i not in shown]
        count = min(3, 5-len(shown))
        if remaining and count:
            content += f' Alternatively return only {{"request_ids":["C#"]}} to open 1 to {count} new IDs from: '+", ".join(remaining)+"."
    return [*messages, {"role": "assistant", "content": reply}, {"role": "user", "content": content}]
