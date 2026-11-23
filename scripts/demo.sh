#!/usr/bin/env bash
# Read one real 10-K end to end: FinReporting -> graph -> JSON schema validation.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
[[ -d .venv ]] || { echo "create .venv first (see docs/06-runbook.md)"; exit 1; }
source .venv/bin/activate
mkdir -p out
TICKER="${1:-AAPL}"
finreader --version
finreader edgar "$TICKER" --out "out/${TICKER}.json"
finreader validate "out/${TICKER}.json"
echo "-> out/${TICKER}.json"
