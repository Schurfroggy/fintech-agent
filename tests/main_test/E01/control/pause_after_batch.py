"""User-requested boundary pause; never changes frozen E01 methods or records.

Observe the 80th batch-1 prediction, SIGSTOP the known experiment PID, then record
whether any request for a later batch was reserved. The runner revalidates all
frozen inputs before every new request, providing a boundary for the 5ms observer.
Do not resume or kill the process automatically: inspect the pause receipt first.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import time


def complete_lines(path):
    data = path.read_bytes()
    return [json.loads(s) for s in data.split(b"\n")[:-1] if s.strip()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--pid", type=int, required=True)
    args = parser.parse_args()
    run = args.run_dir.resolve()
    expected = {(c["case_id"], arm) for c in complete_lines(run / "cases.jsonl") if c["batch"] == 1 for arm in ("E-F1", "E-A1")}
    assert len(expected) == 80
    cases = {c["case_id"]: c for c in complete_lines(run / "cases.jsonl")}
    while True:
        os.kill(args.pid, 0)
        predictions = complete_lines(run / "predictions.jsonl")
        done = {(p["case_id"], p["arm_id"]) for p in predictions if p["batch"] == 1}
        if done == expected:
            os.kill(args.pid, signal.SIGSTOP)
            # No HTTP request or mutation is performed by this controller.
            time.sleep(.05)
            events = {e["request_id"]: e for e in complete_lines(run / "requests.jsonl")}
            later = [e["request_id"] for e in events.values() if cases[e["case_id"]]["batch"] != 1]
            receipt = {"at": datetime.now(timezone.utc).isoformat(), "pid": args.pid,
                       "user_statement": "我注意到有大量错误，在完成第一批数据的测试后先停止一下，研究一下这个问题",
                       "signal": "SIGSTOP", "batch1_records": len(done), "later_batch_request_ids": later,
                       "in_flight_request_ids": [e["request_id"] for e in events.values() if e["event_type"] == "reserved"],
                       "controller_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                       "next_action": "Inspect receipt; no automatic resume"}
            with (run / "user-pause-receipt.json").open("x") as f:
                json.dump(receipt, f, ensure_ascii=False, indent=2)
                f.write("\n")
            print(json.dumps(receipt, ensure_ascii=False), flush=True)
            return
        time.sleep(.005)


if __name__ == "__main__":
    main()
