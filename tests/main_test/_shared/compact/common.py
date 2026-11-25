"""Local experiment records and user-acceptance gate. No model client."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

CODE = Path(__file__).resolve().parent
LOCAL = CODE.parent
ROOT = LOCAL.parent
PLAN = LOCAL / "design-v4/plan.json"
PROTOCOL = "finreader-compact/4.0"
BASELINE = "4624d0a578468a440ca15356a16d2bda98a8a30d"
STATE = CODE / "execution_state.json"


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dump(path, obj, *, exclusive=True):
    with Path(path).open("x" if exclusive else "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def rows(path):
    return [json.loads(s) for s in Path(path).read_text().splitlines() if s.strip()]


def jsonl(path, values):
    with Path(path).open("x", encoding="utf-8") as f:
        for value in values:
            f.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n")


def git_state():
    def call(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)
    return {
        "head": call("rev-parse", "HEAD").decode().strip(),
        "branch": call("branch", "--show-current").decode().strip(),
        "status": call("status", "--porcelain", "--untracked-files=all").decode(),
        "tracked_diff_sha256": hashlib.sha256(call("diff", "--no-ext-diff", "--binary")).hexdigest(),
        "staged_diff_sha256": hashlib.sha256(call("diff", "--cached", "--no-ext-diff", "--binary")).hexdigest(),
    }


def protected_snapshot():
    # Reuse the established protected-path list, not its scores or predictions.
    prior = json.loads((LOCAL / "runs/E07-full-20261124T125850089418Z/manifest.json").read_text())
    paths = set(prior["protected_files_before"])
    paths.add("实验测试规约.md")
    return {p: digest(ROOT / p) for p in sorted(paths)}


def clean_env(work):
    # Preserve HOME only with its existing value; never repurpose it.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "__CF_USER_TEXT_ENCODING") if k in os.environ}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(ROOT / "src"),
               TMPDIR=str(work / "tmp"), XDG_CACHE_HOME=str(work / "tmp"),
               MPLCONFIGDIR=str(work / "tmp/mpl"), TZ="UTC",
               FINREADER_USE_LLM="off", LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false")
    return env


def environment():
    names = ("finreader", "langgraph", "pydantic", "pdfplumber", "openpyxl", "requests")
    return {"platform": platform.platform(), "python": sys.version, "machine": platform.machine(),
            "logical_cpus": os.cpu_count(), "hardware_reference": "Apple M5/10 CPU cores/24 GiB in accepted prior manifest; not re-measured",
            "remote_gpu": None, "concurrency": 1, "packages": {n: metadata.version(n) for n in names}}


def require_authorized(experiment):
    state = json.loads(STATE.read_text())
    if not state["requires_user_acceptance_before_next"]:
        raise RuntimeError("The user's acceptance gate must remain enabled")
    if state["current_experiment"] != experiment or state["status"] != "authorized":
        raise RuntimeError("Experiment is not authorized by the current user-acceptance gate")
    return state


def transition(experiment, status, run_id):
    state = json.loads(STATE.read_text())
    if state["current_experiment"] != experiment:
        raise RuntimeError("Cannot transition a different experiment")
    if status not in {"running", "awaiting_user_acceptance", "needs_review"}:
        raise ValueError("Runner cannot approve an experiment or authorize its successor")
    state.update(status=status, run_id=run_id, updated_at=now())
    state["history"].append({"at": state["updated_at"], "experiment": experiment, "status": status, "run_id": run_id})
    dump(STATE, state, exclusive=False)


def verify_local_policy():
    current = git_state()
    if current["head"] != BASELINE or current["branch"] != "exp":
        raise RuntimeError("Expected baseline on exp")
    if subprocess.check_output(["git", "ls-files", "--", "local-experiments/", "实验测试规约.md"], cwd=ROOT):
        raise RuntimeError("Local experimental artifacts must not be tracked")
    subprocess.run(["git", "check-ignore", "-q", "local-experiments/compact-v4/common.py"], cwd=ROOT, check=True)
    return current
