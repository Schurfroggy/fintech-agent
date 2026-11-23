"""Download A-share annual reports from CNINFO (the official CN disclosure site).

CNINFO is reachable from mainland networks where HuggingFace/Kaggle are not, and
it is the same source FinReporting's CN module uses. Resolve a stock code to its
``orgId`` via CNINFO's search endpoint, then pull the yearly report PDFs.

Usage:
    python scripts/fetch_cn.py 300750 600519 002415 --out data/validation/cn
"""

from __future__ import annotations

import argparse
import hashlib
import re
import json
import time
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"
BASE = "http://www.cninfo.com.cn"
HISTORY = f"{BASE}/new/hisAnnouncement/query"
SEARCH = f"{BASE}/new/information/topSearch/query"


def _post(url: str, data: str) -> bytes:
    req = urllib.request.Request(
        url,
        data=data.encode(),
        headers={
            "User-Agent": UA,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": f"{BASE}/new/disclosure/stock",
        },
    )
    with urllib.request.urlopen(req, timeout=40) as resp:
        return resp.read()


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": f"{BASE}/"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def resolve_org(code: str) -> tuple[str, str]:
    """code -> (orgId, short name)."""
    rows = json.loads(_post(SEARCH, f"keyWord={code}&maxNum=5").decode("utf-8"))
    for row in rows:
        if str(row.get("code")) == code:
            return row["orgId"], row.get("zwjc") or code
    raise RuntimeError(f"cninfo: cannot resolve {code}")


def column_for(code: str) -> str:
    return "sse" if code.startswith(("6", "9")) else "szse"


def list_annual_reports(code: str, org_id: str, years: int) -> list[dict]:
    import datetime as dt

    end = dt.date.today()
    start = end.replace(year=end.year - years)
    data = (
        "pageNum=1&pageSize=30&column={col}&tabName=fulltext&plate=&stock={code}%2C{org}"
        "&searchkey=&secid=&category=category_ndbg_szsh&trade=&seDate={start}~{end}"
        "&sortName=&sortType=&isHLtitle=true"
    ).format(col=column_for(code), code=code, org=org_id, start=start.isoformat(), end=end.isoformat())
    payload = json.loads(_post(HISTORY, data).decode("utf-8"))
    out = []
    for ann in payload.get("announcements") or []:
        title = (ann.get("announcementTitle") or "").replace("<em>", "").replace("</em>", "")
        if "年度报告" not in title or "摘要" in title or "英文" in title:
            continue
        out.append(
            {
                "code": code,
                "org_id": org_id,
                "title": title,
                "date": (ann.get("announcementTime") or 0) and dt.date.fromtimestamp(ann["announcementTime"] / 1000).isoformat(),
                "adjunct": ann["adjunctUrl"],
            }
        )
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("codes", nargs="+")
    parser.add_argument("--years", type=int, default=2)
    parser.add_argument("--out", default="data/validation/cn")
    args = parser.parse_args()

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    manifest: list[dict] = []

    for code in args.codes:
        org_id, name = resolve_org(code)
        reports = list_annual_reports(code, org_id, args.years)
        print(f"{code} {name}: {len(reports)} annual report(s)")
        for report in reports[: args.years]:
            match = re.search(r"(20\d{2})\s*年\s*年度报告", report["title"])
            year = match.group(1) if match else report["title"][:4]
            target = out_root / f"{code}_{year}.pdf"
            if target.exists() and target.stat().st_size > 10_000:
                print(f"  skip existing {target.name}")
                manifest.append({**report, "file": target.name, "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
                continue
            url = "http://static.cninfo.com.cn/" + report["adjunct"]
            blob = _get(url)
            target.write_bytes(blob)
            print(f"  {target.name}  {len(blob) / 1e6:.1f} MB")
            manifest.append(
                {
                    **report,
                    "file": target.name,
                    "url": url,
                    "bytes": len(blob),
                    "sha256": hashlib.sha256(blob).hexdigest(),
                }
            )
            time.sleep(0.6)

    (out_root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"manifest: {out_root / 'manifest.json'} ({len(manifest)} files)")


if __name__ == "__main__":
    main()
