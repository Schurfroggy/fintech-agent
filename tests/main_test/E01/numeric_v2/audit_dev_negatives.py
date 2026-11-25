"""Offline parser audit on frozen development documents, no rescoring or calls."""
from collections import Counter
import json
from dev_common import *
import contract_v2 as new


def main():
    run = ROOT / json.loads((HERE / "active-run.json").read_text())["run_dir"]
    records, documents = [], set()
    for c in rows(run / "cases.jsonl"):
        visible = json.loads((ROOT / c["visible_path"]).read_text())
        for doc in visible["documents"]:
            documents.add((visible["report"], doc["id"]))
            for index, line in enumerate(doc["text"].splitlines(), 1):
                old, fixed = new.v1.source_numbers(line), new.source_numbers(line)
                if old != fixed:
                    added, removed = fixed-old, old-fixed
                    # Every changed observed count must be a positive-to-negative
                    # correction of the same magnitude; no new amount invented.
                    assert all(v < 0 for v in added) and all(v > 0 for v in removed)
                    assert Counter({-v:n for v,n in added.items()}) == removed
                    records.append({"case_id": c["case_id"], "report": visible["report"], "source_id": doc["id"],
                                    "line": index, "text": line, "negative_counts_added": {str(v):n for v,n in added.items()},
                                    "positive_counts_removed": {str(v):n for v,n in removed.items()}})
    jsonl(HERE / "dev-negative-parser-audit.jsonl", records)
    summary = {"development_only": True, "documents_checked": len(documents), "changed_lines": len(records),
               "signed_occurrences_corrected": sum(sum(r["negative_counts_added"].values()) for r in records),
               "reports_affected": len({r["report"] for r in records}), "all_changes_sign_only": True,
               "no_source_text_changed": True, "new_model_calls": 0, "not_a_performance_score": True}
    dump(HERE / "dev-negative-parser-audit-summary.json", summary)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
