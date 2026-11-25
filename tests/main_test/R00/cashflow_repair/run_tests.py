"""Use existing local pytest dependencies; keep test output in the repair area."""
from pathlib import Path
import os
import shutil
import sys

REPAIR = Path(__file__).resolve().parent
ROOT = REPAIR.parents[2]
# Append only: the project's own environment retains dependency precedence.
sys.path.append("/private/tmp/finreader-agent-audit.T5exmQ/venv/lib/python3.13/site-packages")
sys.path.insert(0, str(ROOT / "src"))
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["FINREADER_USE_LLM"] = "off"
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
for key in tuple(os.environ):
    if any(marker in key for marker in ("API_KEY", "ACCESS_TOKEN", "SECRET")):
        os.environ.pop(key, None)
work = REPAIR / "test-work"
work.mkdir(exist_ok=True)
# One legacy test resolves this read-only fixture relative to cwd.
(work / "schemas").mkdir(exist_ok=True)
shutil.copyfile(ROOT / "schemas/mock_reader_result.json", work / "schemas/mock_reader_result.json")
os.chdir(work)


def guard(event, args):
    if event in {"socket.connect", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo"}:
        raise PermissionError("Repair verification is offline")


sys.addaudithook(guard)
import pytest

raise SystemExit(pytest.main(["-q", "-o", "addopts=", "-p", "no:cacheprovider", "--basetemp", str(work / "pytest-temp"),
                             str(ROOT / "tests"), str(REPAIR / "tests")]))
