"""Isolated, zero-network R00 worker. Reads only public input and paired workbook."""
from __future__ import annotations

import argparse
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from unittest.mock import patch

from common import CODE, LOCAL, ROOT, digest, dump

PIN = "67b5b4609fab507d27fb736978f61e7cfca6d9c4"
SOURCES = {"R-U": LOCAL / "datasets/upstream" / PIN, "R-V": ROOT / "vendor/finreporting"}
ENTRY = Path("CN/export_three_statements_excel_cn.py")
AS_OF = "2024-01-01"


def isolate(work, allowed_pdf, paired_workbook=None):
    os.chdir(work)
    temp = work / "tmp"
    temp.mkdir(exist_ok=True)
    tempfile.tempdir = str(temp)
    sys.dont_write_bytecode = True
    keep = {"PATH", "HOME", "LANG", "LC_CTYPE", "LC_ALL", "__CF_USER_TEXT_ENCODING"}
    for key in tuple(os.environ):
        if key not in keep:
            del os.environ[key]
    os.environ.update(TMPDIR=str(temp), XDG_CACHE_HOME=str(temp), MPLCONFIGDIR=str(temp / "mpl"),
                      PYTHONDONTWRITEBYTECODE="1", TZ="UTC", FINREADER_USE_LLM="off",
                      LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false")
    events = []

    def inside(p):
        return isinstance(p, int) or p is None or Path(os.fsdecode(p)).resolve().is_relative_to(work)

    def guard(event, args):
        if event in {"socket.connect", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo", "socket.gethostbyname"}:
            events.append({"event": event})
            raise PermissionError("R00 disallows network")
        if event == "open" and not isinstance(args[0], int):
            path, mode, flags = args
            path = Path(os.fsdecode(path)).resolve()
            if (path.name == ".env" or path.name.startswith(".env.") or path.name in {".netrc", "credentials", "id_rsa", "id_ed25519"}
                    or ".aws" in path.parts or ".ssh" in path.parts):
                events.append({"event": "credentials_blocked"})
                raise PermissionError("R00 disallows credentials")
            allowed_local = (path.is_relative_to(work) or path.is_relative_to(CODE)
                             or path.is_relative_to(SOURCES["R-U"]) or path == allowed_pdf
                             or (paired_workbook is not None and path == paired_workbook))
            if path.is_relative_to(LOCAL) and not allowed_local:
                events.append({"event": "reference_read_blocked", "path": str(path)})
                raise PermissionError("R00 worker cannot read benchmark references or other examples")
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND) and not inside(path):
                events.append({"event": "write_outside_work", "path": str(path)})
                raise PermissionError("R00 writes must remain inside its work directory")
        if event in {"os.mkdir", "os.remove", "os.rmdir", "os.chmod", "os.utime"} and not inside(args[0]):
            events.append({"event": event, "path": str(args[0])})
            raise PermissionError("R00 mutation outside work directory")
        if event in {"os.rename", "os.link", "os.symlink"} and any(not inside(p) for p in args[:2]):
            events.append({"event": event})
            raise PermissionError("R00 link or rename outside work directory")
        if event == "subprocess.Popen":
            argv = args[1]
            if not isinstance(argv, list) or len(argv) < 5 or Path(argv[2]).resolve() != Path(__file__).resolve() or argv[3] != "--extract":
                events.append({"event": "unexpected_child_process"})
                raise PermissionError("R00 permits only its guarded extractor subprocess")

    sys.addaudithook(guard)
    sys.path.insert(0, str(ROOT / "src"))
    return events


def period_text(start, end):
    return f"{start}/{end}" if start else str(end)


def workbook_fields(workbook, symbol):
    """Same neutral column projection for R-U and R-V; no reference lookups."""
    from finreader.adapters.finreporting import FIELD_MAP, MARKETS, PER_SHARE, SHARES, _reported_scale
    from openpyxl import load_workbook
    book = load_workbook(workbook, read_only=True, data_only=True)
    fields = []
    try:
        for statement, sheet in MARKETS["cn"].sheets.items():
            if sheet not in book.sheetnames:
                continue
            row_iter = book[sheet].iter_rows()
            header = [c.value for c in next(row_iter)]
            for cells in row_iter:
                row = dict(zip(header, [c.value for c in cells]))
                raw_symbol = str(row.get("symbol", "")).split(".")[0].zfill(6)
                if raw_symbol != symbol:
                    raise ValueError("Workbook issuer mismatch")
                raw_end = row.get("fiscal_year_end_date")
                end = raw_end.date() if isinstance(raw_end, datetime) else date.fromisoformat(str(raw_end))
                start = None if statement.value == "balance_sheet" else date(end.year, 1, 1)
                for col, cell in zip(header, cells):
                    if col not in FIELD_MAP or cell.value is None:
                        continue
                    unit = "per_share" if col in PER_SHARE else "shares" if col in SHARES else "currency"
                    scale = _reported_scale(row, "cn") if unit == "currency" else 1
                    try:
                        parsed = Decimal(str(cell.value)) * scale
                        value = format(parsed, "f") if parsed.is_finite() else str(cell.value)
                    except (InvalidOperation, ValueError):
                        value = str(cell.value)  # Preserve nonempty invalid output in Precision's denominator.
                    fields.append({"statement": statement.value, "concept": FIELD_MAP[col],
                                   "period": period_text(start, end), "currency": row.get("currency") if unit != "shares" else None,
                                   "scope": str(row.get("statement_scope")).lower(), "value": value, "unit": unit,
                                   "source_id": f"{workbook.name}#{sheet}!{cell.coordinate}"})
    finally:
        book.close()
    return fields


def extract(arm, symbol, pdf, work):
    source = SOURCES[arm]
    workbook = work / "extracted.xlsx"
    command = [sys.executable, "-B", str(Path(__file__).resolve()), "--extract", arm,
               "--symbol", symbol, "--pdf", str(pdf), "--schema-file", str(source / "schemas/CN_Schemas.xlsx"),
               "--raw-out", str(work / "raw.xlsx"), "--out", str(workbook), "--as-of-date", AS_OF]
    proc = subprocess.run(command, cwd=work, capture_output=True, text=True, timeout=400)
    (work / "extractor.stdout.log").write_text(proc.stdout)
    (work / "extractor.stderr.log").write_text(proc.stderr)
    if proc.returncode or not workbook.is_file():
        raise RuntimeError(f"Extractor exit={proc.returncode}; inspect preserved logs")
    return workbook


def reader_from_workbook(case, workbook, work):
    from finreader.adapters import finreporting
    from finreader.concepts import load_taxonomy
    from finreader.config import Settings
    from finreader.export.json_export import validate_file, load_result
    from finreader.graph.nodes import ReaderNodes
    from finreader.graph.state import GraphDeps, RunOptions
    symbol, pdf = case["issuer_id"], ROOT / case["pdf_path"]
    native = work / "reader.json"
    nodes = ReaderNodes(GraphDeps(Settings(_env_file=None, use_llm="off"), load_taxonomy()))
    state = {"run_id": case["run_id"] + "-" + symbol + "-R-P",
             "options": RunOptions(market="cn", symbol=symbol, pdf=str(pdf), output_path=str(native))}

    def paired_extraction(market, **kwargs):
        if market != "cn" or kwargs["symbol"] != symbol or Path(kwargs["pdf"]).resolve() != pdf.resolve():
            raise ValueError("Unexpected paired workbook request")
        return workbook

    # Explicit harness boundary: one already-computed, byte-identical R-V workbook.
    with patch.object(finreporting, "run_extraction", paired_extraction):
        state.update(nodes.load_finreporting(state))
    if not state.get("error"):
        state.update(nodes.validate(state))
    state.update(nodes.export_result(state))
    problems = validate_file(native, ROOT / "schemas/reader_output.schema.json")
    if problems:
        raise ValueError("Reader JSON schema invalid: " + str(problems[:1]))
    result = load_result(native)
    statement_currency = {s.statement: s.currency for s in result.report.statements}
    fields = [{"statement": f.statement.value, "concept": f.canonical_name,
               "period": period_text(f.period_start, f.period_end),
               "currency": f.currency or (statement_currency[f.statement] if f.unit == "per_share" else None),
               "scope": f.consolidation_scope.value, "value": format(f.value, "f"), "unit": f.unit,
               "source_id": f"reader.json#{f.fact_id}"}
              for f in result.report.all_facts if f.value is not None]
    native_status = result.status.value
    status = {"success": "completed", "partial": "partial", "awaiting_review": "partial", "failed": "failed"}[native_status]
    usage = result.model_dump(mode="json")["llm_usage"]
    if any(usage.get(k, 0) for k in ("calls", "prompt_tokens", "completion_tokens")):
        raise RuntimeError("Reader model usage must be zero")
    return fields, native, status, native_status


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--extract":
        arm = sys.argv[2]
        if arm not in SOURCES or "--pdf" not in sys.argv or "--llm-verify" in sys.argv:
            raise ValueError("Only local zero-model extraction is permitted")
        work = Path.cwd().resolve()
        if not work.is_relative_to(LOCAL / "work/compact-v4"):
            raise ValueError("Extractor work path outside experiment area")
        pdf = Path(sys.argv[sys.argv.index("--pdf") + 1]).resolve()
        events = isolate(work, pdf)
        source = SOURCES[arm]
        sys.path[0:0] = [str(source / "CN"), str(source)]
        sys.argv = [str(source / ENTRY), *sys.argv[3:]]
        try:
            runpy.run_path(str(source / ENTRY), run_name="__main__")
        finally:
            dump(work / "extractor_guard.json", {"events": events})
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--arm", choices=("R-U", "R-V", "R-P"), required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--paired-workbook", type=Path)
    parser.add_argument("--paired-sha256")
    args = parser.parse_args()
    case = json.loads(args.case.read_text())
    work = args.work.resolve()
    if not work.is_relative_to(LOCAL / "work/compact-v4") or work.exists():
        raise ValueError("Expected a new isolated work directory")
    work.mkdir(parents=True)
    pdf = (ROOT / case["pdf_path"]).resolve()
    events = isolate(work, pdf, args.paired_workbook.resolve() if args.paired_workbook else None)
    start = time.monotonic()
    result = {"arm_id": args.arm, "case_id": case["case_id"], "issuer_id": case["issuer_id"],
              "input_sha256": digest(pdf), "as_of_date": AS_OF, "model_calls": 0, "tokens": 0,
              "status": "failed", "native_status": None, "fields": [], "workbook": None,
              "workbook_sha256": None, "reader_path": None, "error_code": None}
    try:
        if digest(pdf) != case["pdf_sha256"]:
            raise ValueError("PDF does not match the frozen public input")
        if args.arm in SOURCES:
            workbook = extract(args.arm, case["issuer_id"], pdf, work)
            fields = workbook_fields(workbook, case["issuer_id"])
            result.update(fields=fields, status="completed" if len({f["statement"] for f in fields}) == 3 else "partial")
        else:
            if not args.paired_workbook or digest(args.paired_workbook) != args.paired_sha256:
                raise ValueError("Missing or mismatched R-V workbook")
            workbook = work / "paired-vendor.xlsx"
            shutil.copyfile(args.paired_workbook, workbook)
            if digest(workbook) != args.paired_sha256:
                raise ValueError("Paired workbook changed during copying")
            fields, native, status, native_status = reader_from_workbook(case, workbook, work)
            if digest(workbook) != args.paired_sha256 or digest(args.paired_workbook) != args.paired_sha256:
                raise ValueError("Paired workbook changed during Reader processing")
            result.update(fields=fields, reader_path=native.name, status=status, native_status=native_status,
                          paired_source_sha256=args.paired_sha256)
        result.update(workbook=workbook.name, workbook_sha256=digest(workbook))
        if digest(pdf) != case["pdf_sha256"]:
            raise ValueError("PDF changed during method execution")
    except Exception as exc:
        result.update(status="timeout" if isinstance(exc, subprocess.TimeoutExpired) else "failed", error_code=type(exc).__name__)
        (work / "error.log").write_text(traceback.format_exc())
    result.update(elapsed_ms=round((time.monotonic() - start) * 1000), guard_events=events)
    dump(work / "result.json", result)
    print(json.dumps({k: result[k] for k in ("arm_id", "issuer_id", "status", "error_code")}), flush=True)


if __name__ == "__main__":
    main()
