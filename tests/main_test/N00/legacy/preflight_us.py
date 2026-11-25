"""N00-pre: reproduce the Alphabet Reader output from the two local SEC originals."""

import argparse
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch


EXPERIMENTS = Path(__file__).resolve().parents[1]
ROOT = EXPERIMENTS.parent
PACK = ROOT / "annual-reports-10"
ARCHIVE = ROOT / "classroom-results/results"
SCHEMA = ROOT / "schemas/reader_output.schema.json"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def offline(workdir):
    """Apply before project and third-party imports. Do not load credentials or .env."""
    sys.dont_write_bytecode = True
    for name in tuple(os.environ):
        if any(word in name.upper() for word in ("API_KEY", "TOKEN", "LANGSMITH", "LANGCHAIN")):
            os.environ.pop(name, None)
    os.environ.update(LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false",
                      FINREADER_USE_LLM="off", TMPDIR=str(workdir))
    tempfile.tempdir = str(workdir)
    os.chdir(workdir)
    attempts = []

    def block(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.sendmsg"}:
            attempts.append(event)
            raise PermissionError("N00-pre is offline")
        if event == "open" and isinstance(args[0], (str, bytes)):
            if Path(os.fsdecode(args[0])).name == ".env":
                raise PermissionError("N00-pre prohibits reading .env")

    sys.addaudithook(block)
    return attempts


def run_classroom_reader(result_path):
    """Use the packaged offline exporter and real Reader graph; omit only downstream audit."""
    from finreader.config import Settings
    from finreader.graph import builder
    from finreader.graph.state import RunOptions

    spec = importlib.util.spec_from_file_location("packaged_us_reader", PACK / "read_us_report.py")
    classroom = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(classroom)
    sources = []

    def reader_only(argv, *, sec_source):
        options = RunOptions(market="us", symbol=argv[1], cik=argv[argv.index("--cik") + 1],
                             output_path=argv[argv.index("--out") + 1])
        sources.append(sec_source)
        # The production CLI normally also requires an audit report. N00-pre ends at export.
        state = builder.run_reader(options.symbol, options=options, sec_source=sec_source,
                                   settings=Settings.model_construct(use_llm="off"))
        if state.get("result") is None:
            raise RuntimeError("Reader did not export a result")
        return 0

    with (patch.object(classroom, "finreader_main", reader_only),
          patch.object(builder, "audit_after_export", lambda state: {}),
          patch.object(sys, "argv", ["read_us_report.py", "GOOGL", "--out", str(result_path)])):
        classroom.main()
    return sources[0]


def parse_xml(path):
    from lxml import etree

    parser = etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
    return etree.parse(str(path), parser)


def dei_values(tree, field, inline=False):
    if inline:
        nodes = tree.xpath("//*[@name=$name]", name="dei:" + field)
    else:
        nodes = tree.xpath("//dei:" + field, namespaces={"dei": tree.getroot().nsmap["dei"]})
    return [" ".join("".join(node.itertext()).split()) for node in nodes]


def run(out, attempts, checks):
    from finreader.audit.sec_filing import SecHtmlFiling
    from finreader.export.json_export import validate_file

    def check(identifier, passed, detail):
        checks.append({"id": identifier, "passed": bool(passed), "detail": detail})

    manifest = PACK / "sec-filings.json"
    filing = json.loads(manifest.read_text())["GOOGL"]
    xml_path = PACK / "xbrl" / filing["file"]
    html_path = PACK / "reports" / filing["html_file"]
    old_json = ARCHIVE / "GOOGL.json"
    old_md = ARCHIVE / "GOOGL.analysis.md"
    old_hashes = {path.name: digest(path) for path in (old_json, old_md)}
    old = json.loads(old_json.read_bytes())
    old_name, old_end = old["report"]["company_name"], old["report"]["document"]["period_end"]
    old_heading = old_md.read_text(encoding="utf-8").splitlines()[0]
    check("archived_identity_mismatch", old_name == "AAPL" and old_end != filing["period"]
          and "AAPL" in old_heading, f"{old_json.name}: {old_name}, {old_end}; {old_md.name}: {old_heading}")
    hashes = {p.name: digest(p) for p in (xml_path, html_path)}
    for path, key in [(xml_path, "sha256"), (html_path, "html_sha256")]:
        check("sha256_" + key, hashes[path.name] == filing[key],
              f"{path.relative_to(ROOT)} SHA-256={hashes[path.name]}; manifest={filing[key]}")
    if not all(hashes[path.name] == filing[key] for path, key in [(xml_path, "sha256"), (html_path, "html_sha256")]):
        raise ValueError("Source digest differs from SEC manifest")

    xml, html = parse_xml(xml_path), parse_xml(html_path)
    for tag, expected in [("EntityRegistrantName", ["Alphabet Inc."]),
                          ("EntityCentralIndexKey", ["0001652044"]), ("TradingSymbol", ["GOOG", "GOOGL"]),
                          ("DocumentType", ["10-K"]), ("DocumentFiscalYearFocus", ["2025"]),
                          ("DocumentFiscalPeriodFocus", ["FY"]), ("DocumentPeriodEndDate", [filing["period"]])]:
        instance = sorted(dei_values(xml, tag))
        inline = sorted(dei_values(html, tag, inline=True))
        if tag == "DocumentPeriodEndDate":
            inline = [datetime.strptime(v, "%B %d, %Y").date().isoformat() for v in inline]
        check("dei_" + tag, instance == inline == expected, f"XML={instance}, HTML={inline}, expected={expected}")

    result_path = out / "result.json"
    source = run_classroom_reader(result_path)
    accession_path = "/" + filing["accession"].replace("-", "") + "/"
    check("accession_binding", source.accession == filing["accession"] == "0001652044-26-000018"
          and source.cik == filing["cik"] and accession_path in source.url and accession_path in filing["url"]
          and source.path == html_path and source.sha256 == hashes[html_path.name],
          f"manifest/accession={source.accession}, XML={filing['url']}, HTML={source.url}")
    errors = validate_file(result_path, SCHEMA)
    check("reader_schema", not errors, "Draft 2020-12: " + (str(errors) if errors else "valid"))
    result = json.loads(result_path.read_bytes())
    report, doc = result["report"], result["report"]["document"]
    check("reader_regenerated", result["run_id"] != old["run_id"] and result["error"] is None
          and result["status"] in ["success", "partial"] and result["report"]["company_name"] == filing["code"],
          f"fresh run={result['run_id']}, archived run={old['run_id']}, issuer alias={report['company_name']}, status={result['status']}")
    check("reader_period", doc["period_end"] == filing["period"] and report["fiscal_year"] == 2025,
          f"FY{report['fiscal_year']}, {doc['period_end']}")

    statement_counts = {s["statement"]: len(s["facts"]) for s in report["statements"]}
    check("reader_three_statements", all(statement_counts.get(s, 0) > 0 for s in
          ("balance_sheet", "income_statement", "cash_flow_statement")), str(statement_counts))
    facts = [f for s in report["statements"] for f in s["facts"]]
    index = SecHtmlFiling(source)
    anchors = []
    for name, concept in [("total_assets", "Assets"), ("net_cash_from_operating_activities", "NetCashProvidedByUsedInOperatingActivities")]:
        selected = [f for f in facts if f["canonical_name"] == name and f["period_end"] == filing["period"]]
        if len(selected) != 1:
            check("source_" + name, False, f"{len(selected)} Reader facts for {name} at {filing['period']}")
            continue
        fact = selected[0]
        cells = [c for c in index.matching_cells(fact, 2025) if c.period_end == fact["period_end"]
                 and c.period_start == fact["period_start"] and c.currency == fact["currency"] == "USD"]
        matches = []
        for cell in cells:
            anchor = cell.evidence.anchor
            xml_facts = xml.xpath("//g:" + concept + "[@id=$id]", id=anchor,
                                  namespaces={"g": xml.getroot().nsmap["us-gaap"]})
            if len(xml_facts) != 1:
                continue
            node = xml_facts[0]
            ctx = node.get("contextRef")
            ctx_dates = xml.xpath("//*[@id=$id]/*[local-name()='period']/*/text()", id=ctx)
            ctx_ciks = xml.xpath("//*[@id=$id]/*[local-name()='entity']/*[local-name()='identifier']/text()", id=ctx)
            units = xml.xpath("//*[@id=$id]/*[local-name()='measure']/text()", id=node.get("unitRef"))
            dims = xml.xpath("//*[@id=$id]//*[local-name()='segment' or local-name()='scenario']", id=ctx)
            period_dates = [v for v in (fact["period_start"], fact["period_end"]) if v]
            if (Decimal(node.text) == cell.value == Decimal(fact["value"]) and ctx_dates == period_dates
                    and not dims and units == ["iso4217:USD"] and ctx_ciks == [source.cik]):
                matches.append({"fact_id": fact["fact_id"], "concept": concept, "context": ctx,
                                "currency": cell.currency, "period": ctx_dates, "value": node.text,
                                "html_anchor": anchor, "url": source.url + "#" + anchor,
                                "row": cell.evidence.text, "printed": str(cell.printed), "scale": cell.scale})
        anchors.extend(matches)
        check("source_" + name, bool(matches), "; ".join(f"{m['value']} USD, {m['context']}, HTML #{m['html_anchor']}"
              for m in matches) or "No matching consolidated XML/HTML/Reader fact")
    after = {p.name: digest(p) for p in (old_json, old_md)}
    check("archive_preserved", after == old_hashes, f"before={old_hashes}, after={after}")
    usage = result["llm_usage"]
    check("offline_reader", not attempts and all(usage[k] == 0 for k in ("calls", "prompt_tokens", "completion_tokens")),
          f"socket attempts={attempts}, Reader usage={usage['calls']} calls, {usage['prompt_tokens'] + usage['completion_tokens']} tokens")
    return {"originals": hashes, "manifest_sha256": digest(manifest), "archived_sha256": after,
            "archive_identity": {"company_name": old_name, "period_end": old_end, "run_id": old["run_id"]},
            "source_anchors": anchors, "reader_status": result["status"], "statement_counts": statement_counts,
            "reader_result_sha256": digest(result_path), "model_usage": usage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    out = parser.parse_args().out_dir.resolve()
    if EXPERIMENTS not in out.parents:
        parser.error("output must be below local-experiments")
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        parser.error("output directory must be empty")
    checks = []
    extra = {}
    # A fresh lock directory also prevents concurrent callers from sharing the same output.
    work = out / "work"
    work.mkdir()
    attempts = offline(work)
    try:
        extra = run(out, attempts, checks)
    except Exception as exc:
        checks.append({"id": "execution", "passed": False, "detail": f"{type(exc).__name__}: {exc}"})
    with (out / "checks.json").open("x", encoding="utf-8") as stream:
        json.dump({"checks": checks, **extra}, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    return 0 if checks and all(c["passed"] for c in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
