#!/usr/bin/env bash
# One-command demo: activate the venv, read the two sample filings, validate,
# and show a summary. Safe to re-run.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -d .venv ]]; then
  echo "No .venv found. Run: uv venv --python 3.12 .venv && source .venv/bin/activate && uv pip install -e '.[dev]'"
  exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate
mkdir -p out

echo "== Reader version =="
finreader --version

echo
echo "== 1/3 PDF: data/samples/acme_10k_2025.pdf =="
finreader run data/samples/acme_10k_2025.pdf --out out/acme_pdf.json

echo
echo "== 2/3 XBRL: data/samples/acme_2025.xbrl =="
finreader run data/samples/acme_2025.xbrl --out out/acme_xbrl.json

echo
echo "== 3/3 contract validation + evaluation =="
finreader validate out/acme_pdf.json
finreader eval --dataset data/eval --out out/eval_report.json >/dev/null
python - <<'PY'
import json
s = json.load(open("out/eval_report.json"))["summary"]
print("eval:", {k: s[k] for k in ("documents_evaluated", "fact_f1", "value_exact_match_rate", "schema_compliance_rate")})
PY

echo
echo "Outputs: out/acme_pdf.json, out/acme_xbrl.json, out/eval_report.json"
