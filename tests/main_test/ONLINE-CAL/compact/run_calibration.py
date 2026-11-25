"""Prepare and run ONLINE-CAL only; formal test predictions remain prohibited."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import sys
import time

from online_common import (HERE, ROOT, LOCAL, PLAN, PROTOCOL, ONLINE_ROOT, CONFIG, append, digest, dump,
                           fingerprint, frozen_hashes, git_state, jsonl, now, protected_snapshot,
                           require_current, rows, transition, verify_frozen)
from common import environment, verify_local_policy
from freeze_formal import freeze
import methods
import transport
from pilot_account import credential
import n01_online as legacy


def prepare():
    require_current({"authorized"})
    assert sys.executable == str(ROOT / ".venv/bin/python")
    before = verify_local_policy()
    old_events = legacy._history(LOCAL / "runs")
    unresolved = [e for e in old_events if e["event_type"] != "settled"]
    assert len(old_events) == 47 and len(unresolved) == 1
    held = unresolved[0]
    assert held["event_type"] == "usage_unknown" and held["http_status"] == 402
    response_path = LOCAL / "runs" / held["run_id"] / held["response_path"]
    response = json.loads(response_path.read_text())
    assert response["code"] == 30001 and "insufficient" in response["message"].lower()
    assert not any(e.get("contract_violations") for e in old_events)
    run = ONLINE_ROOT / "ONLINE-CAL" / ("ONLINE-CAL-compact-v4-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    run.mkdir(parents=True)
    for name in ("visible", "reference", "raw", "initial_inputs"):
        (run / name).mkdir()
    for name in ("predictions.jsonl", "requests.jsonl"):
        jsonl(run / name, [])
    nids = json.loads((LOCAL / "runs/N01-pilot-20261124T110418171555Z/before_extraction.json").read_text())["calibration_case_ids"]
    ncases = {c["case_id"]: c for c in rows(LOCAL / "manifests/n01-v1/cases.jsonl")}
    nrefs = {r["case_id"]: r for r in rows(LOCAL / "manifests/reference/n01-v1/facts.jsonl")}
    ecases = {c["case_id"]: c for c in rows(LOCAL / "manifests/e00-v1/cases.jsonl")}
    erefs = {r["case_id"]: r for r in rows(LOCAL / "manifests/reference/e00-v1/facts.jsonl")}
    # Fixed label coverage, prior development examples only; no prediction scores are read.
    eids = [min(cid for cid, r in erefs.items() if cid.startswith("ie-") and r["label"] == "entailed"),
            min(cid for cid, r in erefs.items() if cid.startswith("numeric-") and r["label"] == "refuted")]
    assert [nrefs[c]["has_error"] for c in nids] == [False, True]
    cases, refs, profiles = [], [], []
    rng = random.Random(42)
    for cid in nids + eids:
        old = ncases[cid] if cid in ncases else ecases[cid]
        kind = "numerical_audit" if cid in ncases else cid.split("-")[0]
        source = ROOT / old["visible_path"]
        assert digest(source) == old["visible_sha256"]
        visible = json.loads(source.read_text())
        path = run / "visible" / (cid + ".json")
        dump(path, visible)
        arms = ["N-L", "N-H"] if cid in ncases else ["E-F1", "E-A1"]
        rng.shuffle(arms)
        case = {"case_id": cid, "issuer_id": old["issuer_id"], "kind": kind,
                "split": "previously_seen_development", "arm_ids": (["N-E"] + arms) if cid in ncases else arms,
                "visible_path": str(path.relative_to(ROOT)), "visible_sha256": digest(path),
                "prior_visible_path": old["visible_path"], "prior_visible_sha256": old["visible_sha256"]}
        cases.append(case)
        ref = nrefs[cid] if cid in ncases else erefs[cid]
        refs.append({"case_id": cid, "issuer_id": old["issuer_id"], "kind": kind,
                     **({"has_error": ref["has_error"]} if cid in ncases else {"label": ref["label"]})})
        rule = methods.numerical.rule_arm(visible) if cid in ncases else None
        for arm in arms:
            messages = (methods.numerical.messages(visible, arm, rule if arm == "N-H" else None)
                        if cid in ncases else methods.initial(visible, arm, kind)[0])
            count = legacy.count_prompt(messages)
            assert count + 64 <= transport.LIMITS[arm][0], (cid, arm, count)
            dump(run / "initial_inputs" / (cid + "__" + arm + ".json"), {"messages": messages, "counted_prompt_tokens": count})
            profiles.append({"case_id": cid, "arm_id": arm, "local_prompt_tokens": count,
                             "input_cap": transport.LIMITS[arm][0], "headroom": 64})
    jsonl(run / "cases.jsonl", cases)
    jsonl(run / "reference/facts.jsonl", refs)
    formal = freeze(run / "formal-freeze")
    dump(run / "historical-ledger-review.json", {
        "reviewed_at": now(), "settled_requests": 46,
        "settled_tokens": sum(e["usage"]["total_tokens"] for e in old_events if e["event_type"] == "settled"),
        "unknown_request_id": held["request_id"], "unknown_reservation_tokens": held["reservation"]["total_tokens"],
        "unknown_status": "Still unknown; full 6884-token reservation retained, not converted to zero or resubmitted",
        "raw_error_sha256": digest(response_path), "raw_error_path": str(response_path.relative_to(ROOT)),
        "review_decision": "Confirmed explicit provider HTTP402 insufficient-balance response, not an active request or reasoning violation. Retain historical reserve separately; check current service using the first newly authorized calibration request, stop on any new error.",
        "balance_query": "Official /user/info API retired 2026-08-14; model registry does not prove paid inference is available",
        "balance_query_source": "https://docs.siliconflow.cn/docs/release-notes/overview?release=api-service-adjustment-userinfo-endpoint-deprecation",
        "ledger_sha256": {str(p.relative_to(ROOT)): digest(p) for p in sorted((LOCAL / "runs").glob("*/requests.jsonl"))}})
    inputs = {str(p.relative_to(ROOT)): digest(p) for folder in ("visible", "reference", "initial_inputs", "formal-freeze")
              for p in sorted((run / folder).rglob("*")) if p.is_file()}
    for name in ("cases.jsonl", "historical-ledger-review.json"):
        inputs[str((run / name).relative_to(ROOT))] = digest(run / name)
    inputs[str((HERE / "r01-user-acceptance.json").relative_to(ROOT))] = digest(HERE / "r01-user-acceptance.json")
    for section in ("N01", "E01"):
        inputs.update(formal[section]["source_sha256"])
    inputs.update({str((ROOT / c["prior_visible_path"]).relative_to(ROOT)): c["prior_visible_sha256"] for c in cases})
    manifest = {"protocol_version": PROTOCOL, "experiment_id": "ONLINE-CAL", "run_id": run.name,
                "started_at": now(), "role": "Development calibration; excluded from formal evaluation",
                "plan_sha256": digest(PLAN), "code_sha256": frozen_hashes(), "input_sha256": inputs,
                "git_before": before, "protected_files_before": protected_snapshot(),
                "environment": environment(), "python_executable": sys.executable,
                "model": CONFIG["model"], "max_model_calls": 12, "max_tokens": 53992,
                "planned_cases": 4, "planned_condition_runs": 10, "initial_prompt_profiles": profiles,
                "sampling": "Reuse first clean/error N pilot calibration IDs; lexicographically first previously seen IE entailed and numeric refuted IDs; no prediction scores consulted",
                "arithmetic_contract": "Numeric verdicts require cited original operands and recomputable expression/result; IE uses compact label/citation format; E-A1/E-F3 share constraints",
                "calibration_gate": "All 10 conditions recorded, all outputs structurally valid, no service/budget/usage/model/nonthinking violation. Labels and F1 are descriptive and never a required score threshold.",
                "formal_freeze": {"N01": 60, "E01": 120, "E08": 24, "formal_predictions_started": False},
                "manual_acceptance": "pending", "next_experiment_authorized": False}
    dump(run / "manifest.started.json", manifest)
    transition("running", run)
    print(str(run), flush=True)


def key(run, case, arm):
    return {"protocol_version": PROTOCOL, "run_id": run.name, "experiment_id": "ONLINE-CAL",
            "case_id": case["case_id"], "issuer_id": case["issuer_id"], "arm_id": arm, "attempt": 1}


def measure(run, case, arm, api_key):
    visible = json.loads((ROOT / case["visible_path"]).read_text())
    pred = {**key(run, case, arm), "input_sha256": case["visible_sha256"], "result": None,
            "status": "not_run", "error_code": None, "model_calls": 0, "tokens": 0, "evidence": []}
    trace, stop = [], None
    start = time.monotonic()
    try:
        if arm == "N-E":
            rule = methods.numerical.rule_arm(visible)
            dest = run / "raw" / case["case_id"] / "N-E"
            dest.mkdir(parents=True)
            dump(dest / "rule-output.json", rule)
            pred.update(status="completed", result=rule["result"])
        elif arm.startswith("N-"):
            rule = json.loads((run / "raw" / case["case_id"] / "N-E/rule-output.json").read_text())
            messages = methods.numerical.messages(visible, arm, rule if arm == "N-H" else None)
            assert messages == json.loads((run / "initial_inputs" / (case["case_id"] + "__" + arm + ".json")).read_text())["messages"]
            response = transport.invoke(run, key(run, case, arm), messages, api_key, deadline=start + 420)
            pred.update(status="completed", result=methods.numerical.normalize_response(response["choices"][0]["message"]["content"], visible))
        else:
            messages, catalogue = methods.initial(visible, arm, case["kind"])
            assert messages == json.loads((run / "initial_inputs" / (case["case_id"] + "__" + arm + ".json")).read_text())["messages"]
            shown = list(catalogue) if arm == "E-F1" else []
            for step in range(1, transport.LIMITS[arm][2] + 1):
                response = transport.invoke(run, key(run, case, arm), messages, api_key, step=step, deadline=start + 420)
                choice = response["choices"][0]
                reply = choice["message"]["content"]
                record = {"step": step, "shown_ids": list(shown), "finish_reason": choice.get("finish_reason")}
                trace.append(record)
                obj = methods.old.document(reply)
                if arm != "E-F1" and (step == 1 or "request_ids" in obj):
                    if step == 3:
                        raise ValueError("Third request must submit a verdict")
                    opened = methods.open_ids(reply, catalogue, shown, arm)
                    record["opened_ids"] = opened
                    shown.extend(opened)
                    messages = methods.continue_messages(visible, messages, reply, opened, shown, case["kind"], arm, catalogue, final=step == 2)
                else:
                    pred.update(status="completed", result=methods.decode_final(reply, shown, visible, case["kind"]))
                    break
    except transport.BudgetStop as exc:
        pred.update(status="budget_blocked", error_code=exc.code)
        if exc.code != "input_limit":
            stop = exc.code
    except transport.ServiceStop as exc:
        pred.update(status="failed" if exc.sent else "not_run", error_code=exc.code)
        stop = exc.code
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        pred.update(status="invalid_output", error_code="output_contract", parse_detail=str(exc)[:200])
    assert pred["status"] != "not_run" or pred["error_code"]
    pred["elapsed_ms"] = round((time.monotonic() - start) * 1000)
    dest = run / "raw" / case["case_id"] / arm
    dest.mkdir(parents=True, exist_ok=True)
    dump(dest / "trace.json", {"steps": trace, "status": pred["status"], "error_code": pred["error_code"]})
    pred["raw_output_path"] = str((dest / "trace.json").relative_to(run))
    events = [e for e in transport.history() if e["run_id"] == run.name and e["case_id"] == case["case_id"] and e["arm_id"] == arm]
    pred.update(model_calls=len(events), tokens=sum(e["usage"]["total_tokens"] for e in events if e["event_type"] == "settled"),
                unknown_reserved_tokens=sum(e["reservation"]["total_tokens"] for e in events if e["event_type"] != "settled"))
    if pred["result"]:
        pred["evidence"] = pred["result"].get("evidence_ids", [])
    append(run / "predictions.jsonl", pred)
    print(case["case_id"], arm, pred["status"], pred["error_code"], flush=True)
    return stop


def execute(run):
    verify_frozen(run)
    assert not rows(run / "predictions.jsonl") and not rows(run / "requests.jsonl"), "Never retry an existing online run"
    api_key = credential()
    stop, registry = None, None
    try:
        registry = legacy.check_model(api_key)
    except transport.ServiceStop as exc:
        stop = exc.code
    dump(run / "account-preflight.json", {"at": now(), "registry": registry, "stop_reason": stop,
                                           "balance_confirmed": False, "notes": "Paid availability is verified by the first authorized calibration request"})
    for case in rows(run / "cases.jsonl"):
        for arm in case["arm_ids"]:
            verify_frozen(run)
            if stop and arm != "N-E":
                append(run / "predictions.jsonl", {**key(run, case, arm), "input_sha256": case["visible_sha256"],
                        "status": "not_run", "error_code": "queue_stopped:" + stop, "result": None, "evidence": [],
                        "elapsed_ms": None, "raw_output_path": None, "model_calls": 0, "tokens": 0, "unknown_reserved_tokens": 0})
                continue
            failure = measure(run, case, arm, api_key)
            stop = stop or failure
    dump(run / "execution.finished.json", {"ended_at": now(), "stop_reason": stop,
                                            "formal_predictions_started": False})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "run"))
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare()
    else:
        assert args.run_dir
        execute(args.run_dir.resolve())


if __name__ == "__main__":
    main()
