"""Read the packaged SEC XBRL and audit it against its paired 10-K HTML."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from finreader.adapters import finreporting
from finreader.cli import main as finreader_main
from finreader.filing_source import SecHtmlSource

PACK = Path(__file__).resolve().parent


def main() -> int:
    filings = json.loads((PACK / "sec-filings.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description="Read and audit a packaged SEC 10-K.")
    parser.add_argument("ticker", type=str.upper, choices=sorted(filings))
    parser.add_argument("--out", required=True, type=Path, help="path for the ReaderResult JSON")
    args = parser.parse_args()
    filing = filings[args.ticker]
    xbrl_path = PACK / "xbrl" / filing["file"]
    instance = xbrl_path.read_bytes()
    if hashlib.sha256(instance).hexdigest() != filing["sha256"]:
        parser.error(f"XBRL fingerprint mismatch for {xbrl_path.name}")
    sec_source = SecHtmlSource(
        path=PACK / "reports" / filing["html_file"],
        sha256=filing["html_sha256"],
        accession=filing["accession"],
        cik=filing["cik"],
        period_end=filing["period"],
        filing_date=filing["filing_date"],
        url=f"{filing['url'].rsplit('/', 1)[0]}/{filing['stem']}.htm",
    )

    sys.path.insert(0, str(finreporting.VENDOR / "US"))
    exporter = importlib.import_module("export_three_statements_excel")
    # The bundled metadata pins the exact filing that the input instance belongs to.
    submissions = {"filings": {"recent": {
        "form": ["10-K"],
        "reportDate": [filing["period"]],
        "filingDate": [filing["filing_date"]],
        "accessionNumber": [filing["accession"]],
    }}}
    filing_index = {"directory": {"item": [{"name": xbrl_path.name}]}}

    with TemporaryDirectory(prefix="finreader-local-") as tmp:
        workbook_path = Path(tmp) / f"{args.ticker}.xlsx"
        # Supply the local bytes in place of the exporter's three fetch calls.
        with (
            patch.object(exporter, "get_submissions_json", return_value=submissions),
            patch.object(exporter, "download_filing_index", return_value=filing_index),
            patch.object(exporter, "download_instance_xml", return_value=instance),
        ):
            workbook = exporter.export_three_statements(
                symbol=args.ticker, cik=filing["cik"], out_path=workbook_path,
            )

        with patch.object(finreporting, "run_extraction", return_value=workbook):
            return finreader_main([
                "edgar", args.ticker, "--cik", filing["cik"], "--out", str(args.out.resolve()),
            ], sec_source=sec_source)


if __name__ == "__main__":
    raise SystemExit(main())
