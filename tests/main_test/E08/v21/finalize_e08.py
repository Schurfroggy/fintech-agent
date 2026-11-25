"""Reconstruct dev outputs and verify all previous artifacts stayed unchanged."""
from collections import Counter
import csv
import json
from e08_common import *
import e08_methods as methods
from candidate_v2_1 import contract
from candidate_v2_1 import metrics
import e08_transport as transport


def finalize(run):
    manifest = verify_frozen(run)
    finished = json.loads((run / "finished.json").read_text())
    cases, refs, pp = rows(run / "cases.jsonl"), rows(run / "reference/labels.jsonl"), rows(run / "predictions.jsonl")
    assert len(cases) == 24 and len(pp) == 48
    assert {(p["case_id"], p["arm_id"]) for p in pp} == {(c["case_id"], a) for c in cases for a in ("E-F3", "E-A1")}
    cmap, rmap = {c["case_id"]: c for c in cases}, {r["case_id"]: r for r in refs}
    new_events = [e for e in transport.history() if e["run_id"] == run.name]
    reused_events = rows(run / "reused-events.jsonl")
    events = new_events + reused_events
    checks = []
    def check(name, condition):
        checks.append({"name": name, "passed": bool(condition)})
    for p in pp:
        c, arm = cmap[p["case_id"]], p["arm_id"]
        tag = c["case_id"]+":"+arm
        visible = json.loads((ROOT / c["visible_path"]).read_text())
        messages, catalogue = methods.initial(visible, arm, c["kind"])
        shown = list(catalogue) if arm == "E-F1" else []
        own = sorted([e for e in events if e["case_id"] == c["case_id"] and e["arm_id"] == arm], key=lambda e: e["step"])
        check(tag+":identity", p["input_sha256"] == c["visible_sha256"] and p["issuer_id"] == c["issuer_id"] and p["attempt"] == 1)
        check(tag+":accounting", p["model_calls"] == len(own) and p["tokens"] == sum(e["usage"]["total_tokens"] for e in own if e["event_type"] == "settled"))
        check(tag+":steps", [e["step"] for e in own] == list(range(1, len(own)+1)))
        recomputed = None
        for e in own:
            step = e["step"]
            body = json.loads((run / e["request_path"]).read_text())
            check(tag+f":{step}:input", body == transport.make_body(messages, arm) and fingerprint(body) == e["input_sha256"])
            check(tag+f":{step}:input cap", e["counted_prompt_tokens"] == transport.legacy.count_prompt(messages) and e["counted_prompt_tokens"]+64 <= transport.LIMITS[arm][0])
            if e["event_type"] != "settled" or e["status"] != "completed":
                break
            raw = json.loads((run / e["response_path"]).read_text())
            check(tag+f":{step}:usage", transport.legacy._checked_usage(raw) == e["usage"] and not e["contract_violations"])
            reply = raw["choices"][0]["message"]["content"]
            try:
                obj = methods.wire.document(reply)
                selection = arm in {"E-A1", "E-F3"} and (step == 1 or (step < 3 and "request_ids" in obj))
            except ValueError:
                selection = arm in {"E-A1", "E-F3"} and step == 1
            if selection:
                try:
                    opened = methods.open_ids(reply, catalogue, shown, arm)
                    shown.extend(opened)
                    messages = methods.next_messages(visible, messages, reply, opened, shown, c["kind"], catalogue, arm=arm, final=step == 2)
                except (ValueError, TypeError, KeyError):
                    check(tag+":workflow-error", p["status"] == "invalid_workflow_output")
                    break
            else:
                recomputed = contract.assess(reply, shown, visible, c["kind"])
        check(tag+":five sources", len(shown) <= 5 and len(shown) == len(set(shown)))
        check(tag+":assessment reconstructed", recomputed == p["assessment"])
        if p["status"] == "budget_blocked" and p["error_code"] == "input_limit":
            check(tag+":overflow", transport.legacy.count_prompt(messages)+64 > transport.LIMITS[arm][0])
    before = json.loads((HERE / "before.json").read_text())
    changed = [name for name, h in before["files"].items() if not (ROOT / name).exists() or digest(ROOT / name) != h]
    check("all original artifacts unchanged", not changed)
    check("production unchanged", git_state() == before["git"] and protected_snapshot() == before["protected"])
    check("original E01 and later batches remain paused", json.loads(STATE.read_text())["status"] == "needs_review" and digest(STATE) == before["files"][str(STATE.relative_to(ROOT))])
    scores = [metrics.score(p, rmap[p["case_id"]]) for p in pp]
    groups = aggregate(scores)
    verification = {"checks_passed": sum(c["passed"] for c in checks), "checks_failed": sum(not c["passed"] for c in checks),
                    "checks": checks, "original_files_checked": len(before["files"]), "original_files_changed": changed}
    dump(run / "verification.json", verification)
    assert not verification["checks_failed"]
    jsonl(run / "scores.jsonl", scores)
    with (run / "summary.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(groups[0]))
        writer.writeheader()
        writer.writerows(groups)
    errors = Counter(e["stage"]+":"+e["code"] for p in pp for e in (p["assessment"] or {}).get("errors", []))
    result = {"role": "24 preselected paired cases; 8 seen repair retests and 16 first executions; exploratory ablation", "run_id": run.name, "cases": 24, "conditions": 48, "reused_conditions": 8, "new_conditions": 40,
              "groups": groups, "status_counts": dict(Counter(p["status"] for p in pp)), "error_counts": dict(errors),
              "new_model_calls": len(new_events), "reused_model_calls": len(reused_events),
              "new_tokens": sum(e["usage"]["total_tokens"] for e in new_events if e["event_type"] == "settled"),
              "reused_tokens": sum(e["usage"]["total_tokens"] for e in reused_events),
              "model_calls": len(events), "tokens": sum(p["tokens"] for p in pp),
              "unknown_reserved_tokens": sum(p["unknown_reserved_tokens"] for p in pp),
              "input_tokens": sum(e["usage"]["prompt_tokens"] for e in events if e["event_type"] == "settled"),
              "output_tokens": sum(e["usage"]["completion_tokens"] for e in events if e["event_type"] == "settled"),
              "stop_reason": finished["stop_reason"], "E01_full_later_batches_started": False, "E08_batches": [1, 2, 3],
              "contract_acceptance_count": sum(bool((p["assessment"] or {}).get("contract_valid")) for p in pp),
              "not_a_performance_improvement_claim": True, "original_results_replaced": False}
    dump(run / "results.json", result)
    manifest.update(finished_at=finished["at"], verification_passed=True,
                    outputs_sha256={str(p.relative_to(run)): digest(p) for p in run.rglob("*") if p.is_file()})
    dump(run / "manifest.json", manifest)
    print(json.dumps({k:v for k,v in result.items() if k != "groups"}, ensure_ascii=False))
    for g in groups:
        if g["kind"] == "all" and g["metric"] in {"label_accuracy", "source_traceability_rate", "calculation_pass_rate", "joint_success_rate"}:
            print(json.dumps(g))


if __name__ == "__main__":
    finalize(ROOT / json.loads((HERE / "active-run.json").read_text())["run_dir"])
