"""Offline primitives for protocol fixtures. No client, network or source mutation."""

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def input_fingerprint(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def publish_json_once(path: Path, value):
    """Make a fully written result visible exactly once on the same filesystem."""
    payload = (canonical_json(value) + "\n").encode("utf-8")
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
            os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def visible_claim(example, report_blocks):
    """Assemble a FinDVer prompt input from separate statement and report records."""
    statement = example["statement"]
    if not isinstance(statement, str):
        raise ValueError("statement must be text")
    blocks = []
    for block in report_blocks:
        block_id, content = block["id"], block["text"]
        if not isinstance(block_id, str) or not isinstance(content, str):
            raise ValueError("report blocks require a text identifier and text content")
        blocks.append({"id": block_id, "text": content})
    return {"statement": statement, "evidence_pool": blocks}


class BudgetExceeded(Exception):
    pass


class ReservationBook:
    """In-memory accounting for single-process fixtures; not a durable API ledger."""

    def __init__(self, hard_limit):
        self.limit = hard_limit
        self.used = 0
        self.reservations = {}
        self.finished = set()
        self.lock = Lock()

    def reserve(self, request_id, inputs, outputs):
        with self.lock:
            if any(type(v) is not int or v < 0 for v in (inputs, outputs)):
                raise ValueError("token reservation must use nonnegative integers")
            if request_id in self.reservations or request_id in self.finished:
                raise ValueError("duplicate request")
            amount = inputs + outputs
            if self.used + sum(self.reservations.values()) + amount > self.limit:
                raise BudgetExceeded("hard token budget would be exceeded")
            self.reservations[request_id] = amount

    def settle(self, request_id, actual_tokens):
        with self.lock:
            reserved = self.reservations[request_id]
            if actual_tokens is None:
                return  # A read timeout leaves the full amount pending reconciliation.
            if type(actual_tokens) is not int or actual_tokens < 0:
                raise ValueError("actual token count must be a nonnegative integer")
            self.used += actual_tokens
            del self.reservations[request_id]
            self.finished.add(request_id)
            if actual_tokens > reserved:
                raise ValueError("actual usage exceeded the validated per-request bound")
