"""Offline positive and negative controls on a real table, independent of model outputs."""
import copy
import json
import re

from e00_numeric_contract import decode, fixed_messages
from run_common import EXP, ROOT, hash_file, read_rows


RUN = EXP / "runs/E00-pilot-20261124T112640884081Z"
CASE = "numeric-val-113"
SOURCE = "C187"


def controls():
    record = next(c for c in read_rows(RUN / "cases.jsonl") if c["case_id"] == CASE)
    report_path = ROOT / record["visible_path"]
    if hash_file(report_path) != record["visible_sha256"]:
        raise ValueError("Frozen source changed")
    visible = json.loads(report_path.read_bytes())
    _, shown = fixed_messages(visible)
    table = next(d["text"] for d in visible["documents"] if d["id"] == SOURCE)
    if SOURCE not in shown or "Approximate size(sqft)" not in table:
        raise ValueError("Expected the printed facilities table in the fixed evidence")

    # This control applies to this table's published column order and function names.
    facilities = []
    for line in table.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if "research and development" in cells[-1].casefold():
            facilities.append((cells[0], int(cells[-2].replace(",", ""))))
    if not facilities:
        raise ValueError("Expected at least one qualifying row")
    claim = re.search(r"([\d,]+) square feet", visible["claim"], re.IGNORECASE)
    if not claim:
        raise ValueError("Expected an area claim in square feet")
    stated = int(claim[1].replace(",", ""))
    areas = [area for _, area in facilities]
    total = sum(areas)
    control = {"y": "entailed" if total == stated else "refuted", "e": [SOURCE],
               "o": [[SOURCE, "sqft", areas]], "c": "sum(G1)", "r": total}
    normalized = decode(json.dumps(control), shown, visible)

    wrong_sum = dict(control, r=total + 1)
    absent = copy.deepcopy(control)
    absent["o"][0][2][0] += 1
    absent["r"] += 1
    missing = dict(control, o=[], c=None, r=None)
    rejected = {}
    for name, candidate in [("incorrect_sum", wrong_sum), ("absent_source_value", absent),
                            ("numerical_verdict_without_calculation", missing)]:
        try:
            decode(json.dumps(candidate), shown, visible)
        except ValueError as exc:
            rejected[name] = str(exc)
        else:
            raise AssertionError(f"Negative control unexpectedly accepted: {name}")
    return {"kind": "analyst_programmed_offline_control", "new_model_requests": 0,
            "case_id": CASE, "source_id": SOURCE, "visible_sha256": record["visible_sha256"],
            "qualifying_rows": facilities, "claim_sqft": stated, "sum_sqft": total,
            "locally_constructed_positive_control": normalized, "negative_controls_rejected": rejected}


if __name__ == "__main__":
    print(json.dumps(controls(), ensure_ascii=False, indent=2))
