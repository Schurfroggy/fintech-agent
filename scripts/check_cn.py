"""CN ground truth from Eastmoney's public data API (domestic source).

Eastmoney aggregates the reported statements for A-shares. We only use four
headline annual figures as an independent check on what FinReporting read out of
the PDF. This is a spot check, not a full row-level benchmark.

Usage:
    python scripts/check_cn.py 300750:2024 600519:2025
"""

from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from decimal import Decimal
from pathlib import Path

API = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/120"

FIELDS = {
    "total_assets": ("TOTAL_ASSETS_PK", "TOTAL_ASSETS"),
    "revenue": ("OPERATE_INCOME_PK", "TOTAL_OPERATE_INCOME", "OPERATE_INCOME"),
    "net_income": ("PARENTNETPROFIT",),
    "net_cash_from_operating_activities": ("NETCASH_OPERATE_PK", "NETCASH_OPERATE"),
}


def secucode(code: str) -> str:
    return f"{code}.SH" if code.startswith(("6", "9")) else f"{code}.SZ"


def query(code: str) -> list[dict]:
    params = {
        "reportName": "RPT_F10_FINANCE_MAINFINADATA",
        "columns": "SECUCODE,REPORT_DATE,REPORT_DATE_NAME,"
        "TOTAL_ASSETS_PK,OPERATE_INCOME_PK,PARENTNETPROFIT,NETCASH_OPERATE_PK",
        "filter": f'(SECUCODE="{secucode(code)}")',
        "pageNumber": 1,
        "pageSize": 40,
        "sortTypes": -1,
        "sortColumns": "REPORT_DATE",
    }
    url = f"{API}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if not payload.get("success"):
        raise RuntimeError(payload.get("message"))
    return (payload.get("result") or {}).get("data") or []


def annual_row(rows: list[dict], year: str) -> dict | None:
    for row in rows:
        if str(row.get("REPORT_DATE", "")).startswith(f"{year}-12-31"):
            return row
    return None


def gt_value(row: dict, canonical: str) -> Decimal | None:
    for field in FIELDS[canonical]:
        raw = row.get(field)
        if raw not in (None, ""):
            try:
                return Decimal(str(raw))
            except Exception:  # noqa: BLE001
                continue
    return None


def main() -> None:
    pairs = sys.argv[1:]
    if not pairs:
        print(__doc__)
        return
    for pair in pairs:
        code, year = pair.split(":")
        rows = query(code)
        row = annual_row(rows, year)
        if row is None:
            print(f"{code} {year}: no annual row in Eastmoney response")
            continue
        result_file = Path(f"out/cn_{code}_{year}.json")
        if not result_file.exists():
            result_file = Path(f"out/cn_{code}.json")
        if not result_file.exists():
            print(f"{code}: missing {result_file}; run finreader cn {code} first")
            continue
        result = json.loads(result_file.read_text())
        facts = {f["canonical_name"]: f for st in result["report"]["statements"] for f in st["facts"]}
        # Eastmoney's headline fields are 营业收入 and 归母净利润; prefer those.
        if "operating_revenue" in facts:
            facts["revenue"] = facts["operating_revenue"]
        if "net_income_attributable_to_parent" in facts:
            facts["net_income"] = facts["net_income_attributable_to_parent"]

        print(f"\n== {code} FY{year} ({row.get('REPORT_DATE_NAME')})  reader status={result['status']}")
        for canonical in FIELDS:
            expected = gt_value(row, canonical)
            fact = facts.get(canonical)
            got = Decimal(str(fact["value"])) if fact and fact.get("value") else None
            if expected is None or got is None:
                print(f"  SKIP  {canonical:38s} eastmoney={expected} reader={got}")
                continue
            if expected == 0:
                continue
            ratio = got / expected
            rel = abs(got - expected) / abs(expected)
            power = None
            for exp in (1, 2, 3, 4, 6, 8, 9):
                for base in (Decimal(10) ** exp, Decimal(1) / (Decimal(10) ** exp)):
                    if abs(ratio / base - 1) <= Decimal("0.005"):
                        power = base
                        break
                if power is not None:
                    break
            if rel <= Decimal("0.005"):
                verdict = "OK  "
            elif power is not None:
                verdict = "UNIT"
            elif rel <= Decimal("0.10"):
                verdict = "DEF "  # definitional difference (归母 vs 净利润, 营业总收入 vs 营业收入)
            else:
                verdict = "DIFF"
            print(
                f"  {verdict}  {canonical:38s} "
                f"eastmoney={expected:,} reader={got:,} rel={rel:.4%}"
                + (f"  (unit x{power})" if power is not None else "")
            )


if __name__ == "__main__":
    main()
