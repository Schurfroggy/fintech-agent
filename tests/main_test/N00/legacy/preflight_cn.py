"""N00-pre, CATL FY2025. Run from the repository root with .venv/bin/python -B."""

import argparse
import hashlib
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / "local-experiments"
SOURCE = ROOT / "annual-reports-10/reports/300750-CATL-2025.pdf"
DIGEST = "c15272977147dee7e6935a38ea0e4fd6855370aabb106f54cfe20f7cf6048ec9"
ISSUER = "宁德时代新能源科技股份有限公司"
SYMBOL = "300750"
SCHEMA = ROOT / "schemas/reader_output.schema.json"
VENDOR = ROOT / "vendor/finreporting/CN/export_three_statements_excel_cn.py"
AS_OF = "2026-01-01"
# 1-based physical PDF pages, selected from the original before running the Reader.
# (statement, canonical field, statement heading, heading page, amount row, value page)
ANCHORS = (
    ("balance_sheet", "total_assets", "合并资产负债表", 111, "资产总计", 112),
    ("income_statement", "revenue", "合并利润表", 116, "一、营业总收入", 116),
    ("cash_flow_statement", "net_cash_from_operating_activities", "合并现金流量表", 119,
     "经营活动产生的现金流量净额", 120),
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def isolate(work):
    sys.dont_write_bytecode = True
    os.chdir(work)
    temp = work / "tmp"
    temp.mkdir(exist_ok=True)
    tempfile.tempdir = str(temp)
    # FinReporting's adapter copies the environment to its subprocess. Keep an
    # allowlist so settings, proxies, API credentials and telemetry are never forwarded.
    allowed = {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
    for name in tuple(os.environ):
        if name not in allowed:
            del os.environ[name]
    os.environ.update(TMPDIR=str(temp), PYTHONDONTWRITEBYTECODE="1", TZ="UTC",
                      XDG_CACHE_HOME=str(temp), HOME=str(work))

    def deny_network(event, _args):
        if event.startswith("socket.") and event in {
            "socket.connect", "socket.sendto", "socket.getaddrinfo", "socket.gethostbyname"
        }:
            raise PermissionError(f"Offline preflight blocked {event}")

    sys.addaudithook(deny_network)
    sys.path.insert(0, str(ROOT / "src"))


def run_reader(out, work):
    from finreader.adapters import finreporting
    from finreader.concepts import load_taxonomy
    from finreader.config import Settings
    from finreader.graph.nodes import ReaderNodes
    from finreader.graph.state import GraphDeps, RunOptions

    def offline_vendor(cmd, *, timeout, **_production_options):
        if Path(cmd[1]) != VENDOR or "--pdf" not in cmd or "--llm-verify" in cmd:
            raise ValueError("Unexpected China extractor command")
        # Keep all production arguments. Pin local PDF fiscal-year inference and
        # install the same network guard in the child before executing the vendor CLI.
        argv = [sys.executable, "-B", str(Path(__file__).resolve()), "--vendor",
                *cmd[2:], "--as-of-date", AS_OF]
        run = subprocess.run(argv, cwd=work, timeout=timeout, capture_output=True, text=True)
        (work / "extractor.stdout.log").write_text(run.stdout, encoding="utf-8")
        (work / "extractor.stderr.log").write_text(run.stderr, encoding="utf-8")
        return run

    options = RunOptions(market="cn", symbol=SYMBOL, pdf=str(SOURCE),
                         output_path=str(out / "result.json"))
    state = {"run_id": "N00-pre-CATL-FY2025", "options": options}
    settings = Settings(_env_file=None, use_llm="off")
    nodes = ReaderNodes(GraphDeps(settings, load_taxonomy()))
    with patch.object(finreporting, "subprocess", SimpleNamespace(run=offline_vendor)):
        state.update(nodes.load_finreporting(state))
    if state.get("error"):
        raise RuntimeError(state["error"])
    state.update(nodes.validate(state))
    state.update(nodes.export_result(state))
    return state


def evaluate(out, work, state):
    import pdfplumber
    from finreader.export.json_export import load_result, validate_file

    result_path = out / "result.json"
    result = load_result(result_path)
    report = result.report
    doc = report.document
    checks = []
    evidence = []

    def check(code, passed, detail):
        checks.append({"id": code, "passed": bool(passed), "detail": detail})

    errors = validate_file(result_path, SCHEMA)
    check("reader_schema", not errors, f"{SCHEMA.name}: {len(errors)} violations; {errors[:2]}")
    check("reader_status", result.error is None and result.status.value != "failed",
          f"status={result.status.value}, facts={len(report.all_facts)}, issues={len(result.issues)}")
    pdf = state["pdf_source"]
    fingerprints = [digest(SOURCE), pdf.sha256, digest(pdf.path)]
    check("source_fingerprint", all(x == DIGEST for x in fingerprints),
          f"Original, production snapshot and adapter fingerprint: {fingerprints}")
    source_pages = [1, 9, 10, 111, 112, 116, 119, 120]
    with pdfplumber.open(SOURCE, pages=source_pages) as handle:
        pages = {p.page_number: (p.extract_text() or "").splitlines() for p in handle.pages}

    def evidence_line(page, pattern):
        return next((s for s in pages[page] if re.search(pattern, re.sub(r"\s+", "", s))), "")

    cover = evidence_line(1, f"^{ISSUER}$")
    cover_fy = evidence_line(1, "^2025年年度报告$")
    stock = evidence_line(10, "A股股票简称宁德时代A股股票代码300750$")
    period = evidence_line(9, "^报告期指2025年1月1日至2025年12月31日$")
    check("issuer_identity", cover and stock and doc.company_name == SYMBOL,
          f"p1={cover}; p10={stock}; Reader document.company_name={doc.company_name!r}")
    check("fiscal_year", cover_fy and period and report.fiscal_year == doc.fiscal_year == 2025
          and str(doc.period_end) == "2025-12-31" and doc.fiscal_period == "FY2025",
          f"p1={cover_fy}; p9={period}; Reader FY={report.fiscal_year}, period end={doc.period_end}")
    for statement, field, heading, hp, label, vp in ANCHORS:
        matching = [f for f in report.all_facts if f.statement.value == statement and
                    f.canonical_name == field]
        fact = matching[0] if len(matching) == 1 else None
        head = evidence_line(hp, re.escape(heading) + "$")
        unit = evidence_line(hp, "^单位[：:]千元$")
        cols = evidence_line(hp, "项目(期末余额期初余额|2025年度2024年度)$")
        row = next((s for s in pages[vp] if s.startswith(label + " ")), "")
        match = re.fullmatch(re.escape(label) + r"\s+([\d,]+)\s+[\d,]+", row)
        source_cny = Decimal(match[1].replace(",", "")) * 1000 if match else None
        actual = fact.value if fact is not None else None
        page = fact.source.page if fact is not None else None
        target_start = "None" if statement == "balance_sheet" else "2025-01-01"
        check(field + "_amount", head and unit and cols and match and fact is not None
              and actual == source_cny and fact.currency == "CNY" and fact.scale == 1000
              and fact.consolidation_scope.value == "consolidated",
              f"p{hp} {head} / {unit} / {cols}; p{vp} {row}; Reader CNY={actual}")
        check(field + "_period", fact is not None and fact.fiscal_year == 2025
              and str(fact.period_end) == "2025-12-31" and str(fact.period_start) == target_start
              and fact.period_type.value == ("instant" if statement == "balance_sheet" else "duration")
              and not fact.is_comparative,
              f"Reader start={fact.period_start if fact else None}, end={fact.period_end if fact else None}")
        check(field + "_page", fact is not None and page == vp and
              any(e.location.page == vp for e in fact.evidence),
              f"Original physical PDF page={vp}, Reader source.page={page}")
        evidence.append({"statement": statement, "canonical_name": field, "heading_page": hp,
                         "physical_pdf_page": vp, "source_row": row, "unit": unit,
                         "columns": cols, "reference_cny": str(source_cny) if match else None,
                         "reader_cny": str(actual) if actual is not None else None,
                         "reader_physical_page": page})
    usage = result.llm_usage
    check("zero_model_calls", usage.calls == usage.prompt_tokens == usage.completion_tokens == 0,
          "External socket connections blocked in both processes; usage=" + usage.model_dump_json())
    book = work / "out/finreporting" / state["run_id"] / f"cn_{SYMBOL}_3statements.xlsx"
    check("reader_workbook_fingerprint", doc.sha256 == digest(book),
          f"Reader document.sha256 designates the normalized workbook: {doc.sha256}")
    return {"case_id": state["run_id"], "passed": all(c["passed"] for c in checks), "checks": checks,
            "source": {"path": SOURCE.relative_to(ROOT).as_posix(), "sha256": digest(SOURCE),
                       "snapshot": pdf.path.relative_to(LOCAL).as_posix(), "stock_code": SYMBOL,
                       "legal_issuer": ISSUER, "fiscal_year": 2025,
                       "identity_evidence": {"p1": cover, "p9": period, "p10": stock}},
            "evidence": evidence, "reader": {"issuer_field": doc.company_name, "ticker": doc.ticker,
            "status": result.status.value, "fact_counts": dict(Counter(f.statement.value for f in report.all_facts)),
            "issues": dict(Counter(i.code for i in result.issues)), "llm_usage": usage.model_dump()},
            "method": {"as_of_date": AS_OF, "fiscal_year_inferred_by_vendor": True,
                       "workbook_sha256": doc.sha256, "schema_sha256": digest(SCHEMA),
                       "reader_nodes": ["load_finreporting", "validate", "export_result"]}}


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--vendor":
        if not Path.cwd().is_relative_to(LOCAL) or "--pdf" not in sys.argv or "--llm-verify" in sys.argv:
            raise ValueError("Only the offline local China extractor is supported")
        isolate(Path.cwd())
        sys.path.insert(0, str(VENDOR.parent))
        sys.argv = [str(VENDOR), *sys.argv[2:]]
        runpy.run_path(str(VENDOR), run_name="__main__")
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()
    out = args.out_dir.resolve()
    if not out.is_relative_to(LOCAL) or out == LOCAL:
        parser.error("Output must be a child of local-experiments")
    runs = LOCAL / "runs"
    work = (LOCAL / "work" / out.relative_to(runs)) if out.is_relative_to(runs) else (out / "work")
    for folder in (out, work):
        if folder.exists() and any(folder.iterdir()):
            parser.error(f"Existing artifacts must be preserved: {folder}")
        folder.mkdir(parents=True, exist_ok=True)
    isolate(work)
    if digest(SOURCE) != DIGEST:
        raise RuntimeError("CATL source differs from the preregistered PDF")
    state = run_reader(out, work)
    summary = evaluate(out, work, state)
    (out / "checks.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                                     encoding="utf-8")
    print(f'{len(summary["checks"])} checks; passed={summary["passed"]}; {out / "checks.json"}')
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
