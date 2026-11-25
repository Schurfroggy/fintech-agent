"""Inspect the source archive and run selected data-free regression tests.

Standard library only. Historical source is never executed by check/export.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
SUITES = (
    "local-experiments/compact-v4/test_r00_scoring_v2.py",
    "local-experiments/repairs/e01-numeric-v2-20261125/test_v2.py",
    "local-experiments/repairs/e01-numeric-v2-20261125/metric-refinement-v2_1/test_metrics.py",
)


def safe_path(base, relative):
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"Unsafe relative path: {relative}")
    path = base / rel
    if not path.resolve().is_relative_to(base.resolve()):
        raise ValueError(f"Path escapes source root: {relative}")
    return path


def check(compare_local=False):
    entries = json.loads((BASE / "source_manifest.json").read_text())["files"]
    for key in ("path", "source"):
        if len({item[key] for item in entries}) != len(entries):
            raise ValueError(f"Duplicate {key} in manifest")
    for item in entries:
        path = safe_path(BASE, item["path"])
        source = safe_path(ROOT, item["source"])
        if not item["source"].startswith("local-experiments/") or path.suffix != ".py":
            raise ValueError(f"Not an experimental Python source: {path}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"Source checksum mismatch: {path}")
        ast.parse(data, filename=str(path))
        if compare_local and source.read_bytes() != data:
            raise ValueError(f"Historical source differs: {source}")
    print(f"Validated {len(entries)} source files", flush=True)
    return entries


def restore(destination, entries):
    """Exclusive creation: never overwrite a historical checkout or result file."""
    destination.mkdir(parents=True, exist_ok=False)
    for item in entries:
        target = safe_path(destination, item["source"])
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            output.write(safe_path(BASE, item["path"]).read_bytes())


def unit(entries):
    # Recreate only source in a temporary tree. No local data, .env or run state.
    bootstrap = """
import pathlib, runpy, sys
def block_external(event, args):
    if event.startswith('socket.') or event in {'subprocess.Popen', 'os.system', 'os.posix_spawn'}:
        raise RuntimeError('External access disabled in offline regression tests')
sys.addaudithook(block_external)
suite = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(suite.parent))
sys.argv = [str(suite)]
runpy.run_path(str(suite), run_name='__main__')
"""
    with tempfile.TemporaryDirectory(prefix="fintech-test-sources-") as temp:
        destination = Path(temp) / "checkout"
        restore(destination, entries)
        for suite in SUITES:
            print(f"Offline suite: {suite}", flush=True)
            subprocess.run(
                [sys.executable, "-I", "-B", "-c", bootstrap, str(destination / suite)],
                cwd=destination, check=True,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("check", help="Verify archived source hashes and syntax")
    verify.add_argument("--compare-local", action="store_true")
    commands.add_parser("unit", help="Run selected data-free tests with network blocked")
    export = commands.add_parser("export-layout", help="Restore source only to a NEW directory")
    export.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    entries = check(getattr(args, "compare_local", False))
    if args.command == "unit":
        unit(entries)
    elif args.command == "export-layout":
        restore(args.output.resolve(), entries)
        print(f"Exported source only to {args.output.resolve()}")


if __name__ == "__main__":
    main()
