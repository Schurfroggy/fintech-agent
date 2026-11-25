"""Run 24 preselected E08 pairs, reusing eight byte-exact E-A1 conditions."""
import json
import time
from e08_common import *
import e08_methods as methods
from candidate_v2_1 import contract as contract_v2
import e08_transport as transport
from replay_transport import invoke
from pilot_account import credential


def execute(run):
    manifest = verify_frozen(run)
    assert rows(run / "predictions.jsonl") == rows(run / "reused_predictions.jsonl"), "No automatic retry"
    api_key = credential()
    stop, registry = None, None
    try:
        registry = transport.legacy.check_model(api_key)
    except transport.ServiceStop as exc:
        stop = exc.code
    dump(run / "preflight-recording-recovery.json", {"at": now(), "registry": registry, "stop_reason": stop})
    for case in rows(run / "cases.jsonl"):
        visible = json.loads((ROOT / case["visible_path"]).read_text())
        for arm in case["arm_ids"]:
            if [case["case_id"], arm] not in manifest["new_conditions_list"]:
                continue
            key = {"protocol_version": PROTOCOL, "experiment_id": EXPERIMENT, "run_id": run.name,
                   "case_id": case["case_id"], "issuer_id": case["issuer_id"], "arm_id": arm, "attempt": 1}
            pred = {**key, "status": "not_run", "error_code": None, "assessment": None,
                    "input_sha256": case["visible_sha256"], "kind": case["kind"]}
            started, trace = time.monotonic(), []
            try:
                if stop:
                    pred["error_code"] = "queue_stopped:"+stop
                else:
                    messages, catalogue = methods.initial(visible, arm, case["kind"])
                    initial = json.loads((run / "initial_inputs" / (case["case_id"]+"__"+arm+".json")).read_text())
                    assert messages == initial["messages"] and catalogue == initial["catalogue"]
                    shown = list(catalogue) if arm == "E-F1" else []
                    for step in range(1, transport.LIMITS[arm][2]+1):
                        response = invoke(run, key, messages, api_key, step=step, deadline=started+420)
                        reply = response["choices"][0]["message"]["content"]
                        record = {"step": step, "shown_ids": list(shown), "finish_reason": response["choices"][0].get("finish_reason")}
                        trace.append(record)
                        # Selection errors and final response validity are separate.
                        if arm in {"E-A1", "E-F3"} and step == 1:
                            selection = True
                        elif arm in {"E-A1", "E-F3"} and step < 3:
                            try:
                                selection = "request_ids" in methods.wire.document(reply)
                            except ValueError:
                                selection = False
                        else:
                            selection = False
                        if selection:
                            opened = methods.open_ids(reply, catalogue, shown, arm)
                            shown.extend(opened)
                            record["opened_ids"] = opened
                            messages = methods.next_messages(visible, messages, reply, opened, shown, case["kind"], catalogue, arm=arm, final=step == 2)
                        else:
                            pred["assessment"] = contract_v2.assess(reply, shown, visible, case["kind"])
                            pred["status"] = "returned"
                            break
            except transport.BudgetStop as exc:
                pred.update(status="budget_blocked", error_code=exc.code)
                if exc.code not in {"input_limit", "case_wall_clock_before_dispatch"}:
                    stop = exc.code
            except transport.ServiceStop as exc:
                pred.update(status="failed", error_code=exc.code)
                stop = exc.code
            except (ValueError, TypeError, KeyError, IndexError) as exc:
                pred.update(status="invalid_workflow_output", error_code=str(exc)[:180])
            dest = run / "raw" / (case["case_id"]+"__"+arm+"__recording-recovery.json")
            dump(dest, {"steps": trace, "status": pred["status"]})
            own = [e for e in transport.history() if e["run_id"] == run.name and e["case_id"] == case["case_id"] and e["arm_id"] == arm]
            pred.update(model_calls=len(own), tokens=sum(e["usage"]["total_tokens"] for e in own if e["event_type"] == "settled"),
                        unknown_reserved_tokens=sum(e["reservation"]["total_tokens"] for e in own if e["event_type"] != "settled"),
                        elapsed_ms=round((time.monotonic()-started)*1000), trace_path=str(dest.relative_to(run)))
            append(run / "predictions.jsonl", pred)
            a = pred["assessment"] or {}
            print(case["case_id"], arm, pred["status"], "schema", a.get("schema_valid"), "source", a.get("source_valid"),
                  "calc", a.get("calculation_valid"), "tokens", pred["tokens"], flush=True)
    dump(run / "finished.json", {"at": now(), "stop_reason": stop, "E01_full_later_batches_started": False, "E08_batches": [1, 2, 3]})


if __name__ == "__main__":
    execute(ROOT / json.loads((HERE / "recovery-run.json").read_text())["run_dir"])
