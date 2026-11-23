"""Build a real-world validation corpus from SEC EDGAR.

For each ticker we download the latest 10-K and keep:

  primary.htm          the inline XBRL document (what the Reader parses)
  FilingSummary.xml    SEC's report index (which R*.htm is which statement)
  R*.htm               SEC-rendered statement tables (label + amount ground truth)
  manifest.json        provenance: accession, filed date, URLs, sha256

This is the only free source in this environment that yields *real* statement
values with provenance, because HuggingFace/Kaggle are unreachable from here.

Usage:
    python scripts/fetch_edgar.py AAPL KO JPM --out data/edgar
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

UA = "finreader-research/0.1 (research@example.com)"
BASE = "https://www.sec.gov"
STATEMENT_KEYS = {
    "balance_sheet": ("balance sheet",),
    "income_statement": ("statements of operations", "statement of operations", "statements of income", "income statement"),
    "cash_flow_statement": ("cash flows", "cash flow statement"),
}
SKIP = ("parenthetical", "comprehensive", "shareholders' equity", "stockholders' equity", "equity")


def http_get(url: str, *, binary: bool = False, retries: int = 3) -> bytes | str:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as resp:
                data = resp.read()
            return data if binary else data.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            if exc.code in {403, 429} and attempt < retries - 1:
                time.sleep(2 + attempt * 2)
                continue
            raise
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(1 + attempt)
    raise RuntimeError(f"failed: {url}")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ticker_map() -> dict[str, str]:
    raw = http_get(f"{BASE}/files/company_tickers.json")
    data = json.loads(raw)
    return {row["ticker"].upper(): str(row["cik_str"]).zfill(10) for row in data.values()}


def latest_10k(cik: str) -> dict:
    sub = json.loads(http_get(f"https://data.sec.gov/submissions/CIK{cik}.json"))
    recent = sub["filings"]["recent"]
    for i, form in enumerate(recent["form"]):
        if form == "10-K":
            return {
                "accession": recent["accessionNumber"][i],
                "filed": recent["filingDate"][i],
                "period": recent["reportDate"][i],
                "primary": recent["primaryDocument"][i],
                "company": sub.get("name"),
            }
    raise RuntimeError(f"no 10-K for CIK {cik}")


def parse_filing_summary(xml: str) -> list[dict]:
    out = []
    for block in re.findall(r"<Report .*?</Report>", xml, re.S):
        get = lambda tag: (re.search(rf"<{tag}>(.*?)</{tag}>", block, re.S) or [None, None])[1]  # noqa: E731
        out.append(
            {
                "html": get("HtmlFileName"),
                "short": get("ShortName") or "",
                "long": get("LongName") or "",
                "role": get("Role") or "",
            }
        )
    return out


def pick_statements(reports: list[dict]) -> dict[str, dict]:
    picked: dict[str, dict] = {}
    for report in reports:
        name = report["short"].lower()
        if any(skip in name for skip in SKIP):
            continue
        for statement, keys in STATEMENT_KEYS.items():
            if statement in picked:
                continue
            if any(key in name for key in keys):
                picked[statement] = report
    return picked


def fetch_ticker(ticker: str, ciks: dict[str, str], out_root: Path) -> dict:
    cik = ciks.get(ticker.upper())
    if not cik:
        raise RuntimeError(f"unknown ticker {ticker}")
    filing = latest_10k(cik)
    accn_nodash = filing["accession"].replace("-", "")
    base = f"{BASE}/Archives/edgar/data/{int(cik)}/{accn_nodash}"
    out = out_root / f"{ticker.upper()}_{filing['period']}"
    out.mkdir(parents=True, exist_ok=True)

    summary_xml = http_get(f"{base}/FilingSummary.xml")
    reports = parse_filing_summary(summary_xml)
    statements = pick_statements(reports)

    manifest = {
        "ticker": ticker.upper(),
        "company": filing["company"],
        "cik": cik,
        "accession": filing["accession"],
        "filed": filing["filed"],
        "period": filing["period"],
        "primary_url": f"{base}/{filing['primary']}",
        "statements": {},
    }

    primary_bytes = http_get(f"{base}/{filing['primary']}", binary=True)
    (out / "primary.htm").write_bytes(primary_bytes)
    manifest["primary_sha256"] = sha256(primary_bytes)
    manifest["primary_bytes"] = len(primary_bytes)

    (out / "FilingSummary.xml").write_text(summary_xml, encoding="utf-8")

    for statement, report in statements.items():
        url = f"{base}/{report['html']}"
        html = http_get(url, binary=True)
        (out / report["html"]).write_bytes(html)
        manifest["statements"][statement] = {
            "file": report["html"],
            "short_name": report["short"],
            "url": url,
            "sha256": sha256(html),
        }
        time.sleep(0.15)

    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("tickers", nargs="+")
    parser.add_argument("--out", default="data/edgar")
    args = parser.parse_args()

    ciks = ticker_map()
    out_root = Path(args.out)
    for ticker in args.tickers:
        manifest = fetch_ticker(ticker, ciks, out_root)
        found = ", ".join(manifest["statements"]) or "NONE"
        print(f"{ticker:6s} {manifest['period']}  {manifest['company'][:40]:40s} statements: {found}")
        time.sleep(0.3)


if __name__ == "__main__":
    main()
