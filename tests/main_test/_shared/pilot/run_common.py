"""Local experiment record creation and tracked-tree integrity checks."""
import csv
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

EXP = Path(__file__).resolve().parents[1]
ROOT = EXP.parent
PROTO = "finreader-pilot/1.0"
HEAD = "4624d0a578468a440ca15356a16d2bda98a8a30d"
CSV_COLS = ("protocol_version,run_id,exp_id,arm_id,stratum,metric_id,n_planned,n_attempted,"
            "n_completed,n_pending,n_failed,numerator,denominator,value,unit").split(",")

def now():
    return datetime.now(timezone.utc).isoformat()

def hash_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def json_out(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")

def jsonl(path, rows):
    with path.open("x", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")

def read_rows(path):
    return [json.loads(s) for s in path.read_text().splitlines()]

def summary_out(path, rows):
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_COLS)
        writer.writeheader()
        writer.writerows(rows)

def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)

def tree():
    status = git("status", "--porcelain", "--untracked-files=all").decode()
    tracked = git("diff", "--no-ext-diff", "--binary")
    staged = git("diff", "--cached", "--no-ext-diff", "--binary")
    return {"head":git("rev-parse","HEAD").decode().strip(), "branch":git("branch","--show-current").decode().strip(),
            "status":status, "tracked_diff_sha256":hashlib.sha256(tracked).hexdigest(),
            "staged_diff_sha256":hashlib.sha256(staged).hexdigest()}

def sysctl_value(name):
    result = subprocess.run(["sysctl", "-n", name], text=True, capture_output=True)
    return result.stdout.strip() if result.returncode == 0 else None

def start(exp_id, scripts):
    snapshot = tree()
    if snapshot["head"] != HEAD or snapshot["branch"] != "exp":
        raise RuntimeError("The preregistered revision on exp is required")
    if git("ls-files", "--", "实验测试规约.md", "local-experiments/"):
        raise RuntimeError("Private paths are tracked")
    git("check-ignore", "-q", "--", "实验测试规约.md")
    git("check-ignore", "-q", "--", "local-experiments/src/run_common.py")
    run_id = exp_id + "-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run = EXP / "runs" / run_id
    run.mkdir()
    (EXP / "work" / run_id).mkdir()
    versions = {dist.metadata["Name"]: dist.version for dist in metadata.distributions() if dist.metadata["Name"]}
    paths = [EXP / "src" / name for name in scripts] + [Path(__file__).resolve()]
    paths.extend(sorted((EXP / "tests").glob("*.py")))
    manifest = {"protocol_version":PROTO, "exp_id":exp_id, "run_id":run_id, "started_at":now(),
                "protocol_sha256":hash_file(ROOT / "实验测试规约.md"), "git_before":snapshot,
                "code_commit":HEAD, "code_sha256":{str(p.relative_to(ROOT)):hash_file(p) for p in paths},
                "environment":{"platform":platform.platform(),"machine":platform.machine(),"python":sys.version,
                "cpu":sysctl_value("machdep.cpu.brand_string"),
                "cores":os.cpu_count(),"memory_bytes":sysctl_value("hw.memsize"),"hardware_note":"null 表示宿主沙箱未开放该项 sysctl 查询",
                "packages":dict(sorted(versions.items())), "concurrency":1},
                "model":None,"prompts":None,"budget":{"model_requests":0,"tokens":0},"commands":[]}
    return run, manifest

def offline_env(tmp):
    tmp.mkdir(parents=True, exist_ok=True)
    env = {k: os.environ[k] for k in ("PATH","LANG","LC_ALL","LC_CTYPE","__CF_USER_TEXT_ENCODING") if k in os.environ}
    env.update(TMPDIR=str(tmp),XDG_CACHE_HOME=str(tmp),MPLCONFIGDIR=str(tmp / "mpl"),
               PYTHONDONTWRITEBYTECODE="1",HOME=str(tmp),TZ="UTC",PYTHONPATH=str(ROOT / "src"))
    return env

def finish(run, manifest):
    manifest.update(ended_at=now(), git_after=tree(), cases_sha256=hash_file(run / "cases.jsonl"))
    manifest["tree_preserved"] = manifest["git_before"] == manifest["git_after"]
    json_out(run / "manifest.json", manifest)
    if not manifest["tree_preserved"]:
        raise RuntimeError("Repository state changed. See manifest.")
