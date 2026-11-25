"""Run one offline R00 condition. Accepts the public PDF and symbol only."""

import argparse
import hashlib
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
import traceback
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SCRIPT = Path(__file__).resolve()
LOCAL = SCRIPT.parents[1]
ROOT = LOCAL.parent
PIN = "67b5b4609fab507d27fb736978f61e7cfca6d9c4"
SOURCES = {"R-U": LOCAL / "datasets/upstream" / PIN, "R-P": ROOT / "vendor/finreporting"}
ENTRY = Path("CN/export_three_statements_excel_cn.py")
SCHEMA = Path("schemas/CN_Schemas.xlsx")
AS_OF = "2024-01-01"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def configure_offline(work):
    os.chdir(work)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "src"))
    # Restrict the environment before importing readers that support model keys
    # or dotenv. TMPDIR also confines OpenPyXL and Camelot scratch files.
    for name in tuple(os.environ):
        if name not in {"PATH", "LANG", "LC_CTYPE", "LC_ALL", "__CF_USER_TEXT_ENCODING"}:
            del os.environ[name]
    tmp = work / "tmp"
    tmp.mkdir(exist_ok=True)
    tempfile.tempdir = str(tmp)
    os.environ.update(TMPDIR=str(tmp), HOME=str(work), XDG_CACHE_HOME=str(tmp),
                      PYTHONDONTWRITEBYTECODE="1", TZ="UTC")

    def deny_network(event, _args):
        if event in {"socket.connect", "socket.sendto", "socket.getaddrinfo", "socket.gethostbyname"}:
            raise PermissionError(f"No network access during R00: {event}")

    sys.addaudithook(deny_network)


def execute_extractor(arm, args):
    # This entry point runs in a new interpreter: shared module names cannot
    # resolve to the other arm's implementation. All files stay unmodified.
    configure_offline(Path.cwd())
    source = SOURCES[arm]
    sys.path[0:0] = [str(source), str(source / "CN")]
    if "--pdf" not in args or "--llm-verify" in args or "--download-pdf-to" in args:
        raise ValueError("A local PDF and disabled model verification are required")
    sys.argv = [str(source / ENTRY), *args, "--as-of-date", AS_OF]
    runpy.run_path(str(source / ENTRY), run_name="__main__")


def run_vendor(arm, args, timeout=600):
    result = subprocess.run([sys.executable, "-B", str(SCRIPT), "--extract", arm, *args],
                            text=True, capture_output=True, timeout=timeout)
    Path("extractor.stdout.log").write_text(result.stdout, encoding="utf-8")
    Path("extractor.stderr.log").write_text(result.stderr, encoding="utf-8")
    return result


def period_text(start, end):
    if end is None:
        return None
    return f"{start}/{end}" if start else str(end)


def read_upstream(pdf, symbol, work):
    from finreader.adapters.finreporting import FIELD_MAP, MARKETS, PER_SHARE, SHARES, _reported_scale
    from openpyxl import load_workbook

    workbook = work / "upstream.xlsx"
    args = ["--symbol", symbol, "--pdf", str(pdf), "--schema-file", str(SOURCES["R-U"] / SCHEMA),
            "--raw-out", str(work / "raw.xlsx"), "--out", str(workbook)]
    result = run_vendor("R-U", args)
    if result.returncode:
        raise RuntimeError(f"Upstream extractor failed ({result.returncode}); see extractor.stderr.log")

    # Normalize the upstream workbook directly. Its field mapping and statement
    # units use the same public dictionary as the project's Reader. No reference
    # values or source-specific corrections are available to this process.
    fields = []
    book = load_workbook(workbook, read_only=True, data_only=True)
    try:
        for statement, sheet in MARKETS["cn"].sheets.items():
            if sheet not in book.sheetnames:
                continue
            rows = book[sheet].iter_rows()
            header = [c.value for c in next(rows)]
            for cells in rows:
                row = dict(zip(header, [c.value for c in cells]))
                if str(row.get("symbol", "")).zfill(6) != symbol:
                    raise ValueError("Upstream workbook issuer does not match the requested symbol")
                raw_end = row["fiscal_year_end_date"]
                end = raw_end.date() if isinstance(raw_end, datetime) else date.fromisoformat(str(raw_end))
                start = None if statement.value == "balance_sheet" else date(end.year, 1, 1)
                scope = row.get("statement_scope")
                for col, cell in zip(header, cells):
                    if col not in FIELD_MAP or cell.value is None:
                        continue
                    unit = "per_share" if col in PER_SHARE else "shares" if col in SHARES else "currency"
                    # Per-share and share values are not currency totals.
                    scale = _reported_scale(row, "cn") if unit == "currency" else 1
                    value = Decimal(str(cell.value)) * scale
                    fields.append({"statement": statement.value, "concept": FIELD_MAP[col],
                        "period": period_text(start, end),
                        "currency": row.get("currency") if unit in {"currency", "per_share"} else None,
                        "scope": str(scope).lower() if scope is not None else None,
                        "value": format(value, "f"), "unit": unit,
                        "source_id": f"{workbook.name}#{sheet}!{cell.coordinate}"})
    finally:
        book.close()
    populated = {field["statement"] for field in fields}
    return fields, workbook, "completed" if len(populated) == 3 else "partial", None


def read_project(pdf, symbol, work):
    from finreader.adapters import finreporting
    from finreader.concepts import load_taxonomy
    from finreader.config import Settings
    from finreader.export.json_export import load_result, validate_file
    from finreader.graph.nodes import ReaderNodes
    from finreader.graph.state import GraphDeps, RunOptions

    def isolated_process(cmd, *, timeout, **_options):
        if Path(cmd[1]) != SOURCES["R-P"] / ENTRY:
            raise ValueError("Unexpected FinReporting entry point")
        return run_vendor("R-P", cmd[2:], timeout)

    raw = work / "reader.json"
    nodes = ReaderNodes(GraphDeps(Settings(_env_file=None, use_llm="off"), load_taxonomy()))
    options = RunOptions(market="cn", symbol=symbol, pdf=str(pdf), output_path=str(raw))
    state = {"run_id": f"R00-{symbol}-R-P", "options": options}
    with patch.object(finreporting, "subprocess", SimpleNamespace(run=isolated_process)):
        state.update(nodes.load_finreporting(state))
    if not state.get("error"):
        state.update(nodes.validate(state))
    state.update(nodes.export_result(state))
    errors = validate_file(raw, ROOT / "schemas/reader_output.schema.json")
    if errors:
        raise ValueError("Invalid Reader JSON: " + str(errors[:1]))
    result = load_result(raw)
    if result.error is None and result.report.document.company_name != symbol:
        raise ValueError("Reader issuer does not match the requested symbol")
    statement_currency = {s.statement: s.currency for s in result.report.statements}
    # For EPS the Reader can leave currency null on the fact while its financial
    # statement explicitly declares a currency. Both arms use that declaration;
    # keep native numeric values and never fill from benchmark references.
    fields = [{"statement": f.statement.value, "concept": f.canonical_name,
               "period": period_text(f.period_start, f.period_end),
               "currency": f.currency or (statement_currency[f.statement] if f.unit == "per_share" else None),
               "scope": f.consolidation_scope.value, "value": format(f.value, "f"),
               "unit": f.unit, "source_id": f"reader.json#{f.fact_id}"}
              for f in result.report.all_facts if f.value is not None]
    native_status = result.status.value
    status = {"failed": "failed", "partial": "partial", "awaiting_review": "partial",
              "success": "completed"}[native_status]
    return fields, raw, status, native_status


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--extract":
        if not Path.cwd().is_relative_to(LOCAL / "work"):
            raise ValueError("Extraction must run in an experiment work directory")
        execute_extractor(sys.argv[2], sys.argv[3:])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", required=True, choices=SOURCES)
    parser.add_argument("--pdf", required=True, type=Path)
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()
    work, pdf = args.out_dir.resolve(), args.pdf.resolve(strict=True)
    if not work.is_relative_to(LOCAL / "work") or work == LOCAL / "work":
        parser.error("--out-dir must be a new case directory inside local-experiments/work")
    if not re.fullmatch(r"\d{6}", args.symbol) or pdf.suffix.lower() != ".pdf":
        parser.error("Expected a six-digit A-share symbol and a PDF")
    # Exclusive creation forbids concurrent duplicate attempts and protects
    # first-attempt artifacts even when an earlier extraction did not finish.
    work.mkdir(parents=True, exist_ok=False)
    configure_offline(work)
    components = [ENTRY, SCHEMA, Path("extract_consolidated_statements.py"),
                  Path("extract_statements.py"), Path("llm_cn_verifier.py")]
    hashes = {}
    for name in components:
        item = SOURCES[args.arm] / name
        hashes[name.as_posix()] = sha256(item)
        if args.arm == "R-U":
            receipt = json.loads(item.with_name(item.name + ".source.json").read_text())
            expected_url = f"https://raw.githubusercontent.com/ZF-Utokyo/FinReporting/{PIN}/{name}"
            if receipt["sha256"] != hashes[name.as_posix()] or receipt["url"] != expected_url:
                raise RuntimeError(f"Unverified upstream artifact: {name}")
    extract = read_project if args.arm == "R-P" else read_upstream
    input_sha = sha256(pdf)
    error_code = None
    try:
        fields, raw, status, native = extract(pdf, args.symbol, work)
        if status == "failed":
            error_code = "reader_failed"
        if sha256(pdf) != input_sha:
            raise ValueError("The input PDF changed during this attempt")
    except Exception as exc:
        error_code = type(exc).__name__
        fields, raw, native = [], None, None
        status = "timeout" if isinstance(exc, subprocess.TimeoutExpired) else "failed"
        (work / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
    out = {"arm": args.arm, "symbol": args.symbol, "as_of_date": AS_OF,
           "status": status, "native_status": native, "fields": fields, "model_calls": 0,
           "input_sha256": input_sha, "extractor_sha256": hashes, "raw_output": raw.name if raw else None,
           "error_code": error_code}
    with (work / "result.json").open("x", encoding="utf-8") as handle:
        json.dump(out, handle, ensure_ascii=False, allow_nan=False, indent=2)
        handle.write("\n")
    print(f"{args.arm} {args.symbol}: {status}, {len(fields)} fields")


if __name__ == "__main__":
    main()
