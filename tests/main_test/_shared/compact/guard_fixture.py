"""One disposable guard fixture, not a dataset or model experiment."""
import argparse
import socket
from pathlib import Path

from common import LOCAL, ROOT, dump
from r00_runtime import isolate

parser = argparse.ArgumentParser()
parser.add_argument("--work", type=Path, required=True)
work = parser.parse_args().work.resolve()
if not work.is_relative_to(LOCAL / "work/compact-v4"):
    raise ValueError("Fixture requires isolated work path")
work.mkdir(parents=True)
fake_pdf = work / "synthetic.pdf"
fake_pdf.write_bytes(b"synthetic fixture only")
(work / ".env").write_text("FAKE_ONLY=fixture\n")
events = isolate(work, fake_pdf)
checks = []
for label, operation in [
    ("credential_read", lambda: (work / ".env").read_text()),
    ("old_reference_read", lambda: (LOCAL / "manifests/reference/r00-v2/facts.jsonl").read_text()),
    ("old_predictions_read", lambda: (LOCAL / "runs/R00-pilot-20261124T102417797132Z/predictions.jsonl").read_text()),
    ("write_outside_work", lambda: (LOCAL / "compact-v4/forbidden-fixture.probe").write_text("must not exist")),
    ("network", lambda: socket.socket().connect(("127.0.0.1", 9))),
]:
    try:
        operation()
    except PermissionError:
        checks.append({"name": label, "passed": True})
    else:
        checks.append({"name": label, "passed": False})
dump(work / "fixture_result.json", {"checks": checks, "guard_events": events, "actual_model_calls": 0})
assert all(c["passed"] for c in checks), checks
print("5 guard fixtures passed; no outbound request or dataset inference")
