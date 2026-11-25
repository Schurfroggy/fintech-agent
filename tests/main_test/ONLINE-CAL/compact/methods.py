"""Shared E-A1/E-F3 contract: 3 sources/open, 5 distinct full sources/case."""
from online_common import CONFIG
import e00_calibration as retrieval
import e00_v2_methods as old
import e00_numeric_contract as numeric_contract
import n01_methods as numerical


def final_instruction(kind):
    return numeric_contract.FINAL if kind == "numeric" else old.FINAL


def initial(visible, arm, kind):
    if arm == "E-F1":
        ids = [d["id"] for d in retrieval.ranked(visible)[:5]]
        user = retrieval.prefix(visible) + "\n\n" + retrieval.evidence(visible, ids) + "\n\n" + final_instruction(kind)
        return [{"role": "system", "content": old.SYSTEM}, {"role": "user", "content": user}], ids
    assert arm in {"E-A1", "E-F3"}
    messages, ids = old.selector_messages(visible)
    allowed = ids if arm == "E-A1" else ids[:5]
    messages[-1]["content"] += "\nAllowed full-source IDs: " + ", ".join(allowed) + ". Across all opens, at most 5 distinct full sources."
    return messages, ids


def open_ids(reply, catalogue, shown, arm):
    allowed = catalogue if arm == "E-A1" else catalogue[:5]
    remaining = [i for i in allowed if i not in shown]
    ids = old.decode_selection(reply, remaining)
    if len(ids) > min(3, 5 - len(shown)):
        raise ValueError("Cumulative full-source limit exceeded")
    return ids


def continue_messages(visible, messages, reply, opened, shown, kind, arm, catalogue, *, final):
    user = "New full source material\n\n" + retrieval.evidence(visible, opened) + "\n\n" + final_instruction(kind)
    if not final:
        allowed = catalogue if arm == "E-A1" else catalogue[:5]
        remaining = [i for i in allowed if i not in shown]
        count = min(3, 5 - len(shown))
        if remaining and count:
            user += f' Alternatively return only {{"request_ids":["C#"]}} to open 1 to {count} new IDs from: ' + ", ".join(remaining) + "."
    return [*messages, {"role": "assistant", "content": reply}, {"role": "user", "content": user}]


def decode_final(reply, shown, visible, kind):
    if kind == "numeric":
        return numeric_contract.decode(reply, shown, visible)
    result = old.decode_answer(reply, shown)
    if "request_ids" in result:
        raise ValueError("Final step must submit a verdict")
    if result["label"] != "review" and not result["evidence_ids"]:
        raise ValueError("A non-review verdict requires a full-source citation")
    return result
