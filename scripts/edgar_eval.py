"""Row-level check of the Reader against SEC's rendered statements (R*.htm).

Caveat that matters: for these filings the Reader parses the same iXBRL the R
files were rendered from, so this measures *pipeline correctness* (concept
alignment, period assignment, scale, sign) — not PDF layout robustness.

Method: parse each R*.htm into rows (label + one value per column date), align a
row to a canonical concept through the same taxonomy the Reader uses, then compare
against the Reader's fact for the same concept and period.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

from lxml import html as lxml_html

from finreader.extraction.numbers import detect_scale, parse_amount, parse_dates
from finreader.mapping import CanonicalMapper
from finreader.mapping.taxonomy import normalize_label
from finreader.models import StatementType

STATEMENT_BY_DIR = {
    "balance_sheet": StatementType.BALANCE_SHEET,
    "income_statement": StatementType.INCOME_STATEMENT,
    "cash_flow_statement": StatementType.CASH_FLOW_STATEMENT,
}


def table_rows(path: Path) -> list[list[str]]:
    doc = lxml_html.fromstring(path.read_text(encoding="utf-8", errors="replace"))
    tables = doc.xpath("//table")
    if not tables:
        return []
    table = max(tables, key=lambda t: len(t.xpath(".//tr")))
    rows = []
    for tr in table.xpath(".//tr"):
        cells = [re.sub(r"\s+", " ", (c.text_content() or "")).strip() for c in tr.xpath("./td|./th")]
        if any(cells):
            rows.append(cells)
    return rows


def column_dates(rows: list[list[str]]) -> dict[int, str]:
    """Map cell index -> ISO date, from the header row(s)."""
    best: dict[int, str] = {}
    for cells in rows[:8]:
        found: dict[int, str] = {}
        for idx, cell in enumerate(cells):
            dates = parse_dates(cell)
            if dates:
                found[idx] = dates[0].isoformat()
        if len(found) > len(best):
            best = found
        if len(best) >= 1 and any("12 months" in " ".join(c).lower() or "year" in " ".join(c).lower() for c in rows[:3]):
            break
    return best


def value_at(cells: list[str], index: int) -> Decimal | None:
    if index >= len(cells):
        return None
    parsed = parse_amount(cells[index])
    return parsed.value if parsed.ok else None


def evaluate_case(case_dir: Path, result_path: Path, mapper: CanonicalMapper) -> dict:
    manifest = json.loads((case_dir / "manifest.json").read_text())
    result = json.loads(result_path.read_text())
    facts = [f for st in result["report"]["statements"] for f in st["facts"]]

    per_statement: dict[str, dict[str, int]] = {}
    examples: list[str] = []

    for statement_name, meta in manifest["statements"].items():
        statement = STATEMENT_BY_DIR[statement_name]
        path = case_dir / meta["file"]
        rows = table_rows(path)
        if not rows:
            continue
        cols = column_dates(rows)
        scale = detect_scale(" ".join(" ".join(r) for r in rows[:6])) or 1
        counts = {"rows": 0, "aligned": 0, "match": 0, "mismatch": 0, "missing": 0, "unmapped_label": 0}

        for cells in rows:
            if len(cells) < 2:
                continue
            label = cells[0]
            if not label or len(label) < 3 or label.endswith(":"):
                continue
            decision = mapper.map_label(label, statement)
            if decision.canonical_name is None:
                counts["unmapped_label"] += 1
                continue
            counts["aligned"] += 1
            # SEC's rendered tables sometimes put an extra leading cell in data rows,
            # so align amounts to dates by right-aligning the numeric cells.
            ordered_dates = [d for _idx, d in sorted(cols.items())]
            numeric = [v for _i, v in sorted((i, value_at(cells, i)) for i in range(len(cells)) if value_at(cells, i) is not None)]
            if not numeric:
                continue
            paired = list(zip(ordered_dates[-len(numeric) :], numeric))
            for iso, gt in paired:
                unit_scale = 1 if "per share" in label.lower() else scale
                expected = gt * unit_scale
                counts["rows"] += 1
                match = next(
                    (
                        f
                        for f in facts
                        if f["canonical_name"] == decision.canonical_name
                        and f["period_end"] == iso
                        and f["value_status"] == "present"
                    ),
                    None,
                )
                if match is None:
                    counts["missing"] += 1
                    if len(examples) < 4:
                        examples.append(f"MISS {statement_name} {label!r} {iso} gt={expected}")
                    continue
                if Decimal(match["value"]) == expected:
                    counts["match"] += 1
                else:
                    counts["mismatch"] += 1
                    if len(examples) < 6:
                        examples.append(
                            f"DIFF {statement_name} {label!r} {iso} gt={expected} reader={match['value']}"
                        )
        per_statement[statement_name] = counts

    return {"ticker": manifest["ticker"], "period": manifest["period"], "statements": per_statement, "examples": examples}


def main() -> None:
    mapper = CanonicalMapper()
    root = Path("data/edgar")
    out = Path("out")
    totals = {"aligned": 0, "match": 0, "mismatch": 0, "missing": 0, "unmapped_label": 0}

    for case_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        manifest = json.loads((case_dir / "manifest.json").read_text())
        result_path = out / f"edgar_{manifest['ticker']}.json"
        if not result_path.exists():
            print(f"{manifest['ticker']}: no Reader output, run finreader first")
            continue
        report = evaluate_case(case_dir, result_path, mapper)
        print(f"\n== {report['ticker']} {report['period']}")
        for statement, c in report["statements"].items():
            denom = c["match"] + c["mismatch"] + c["missing"]
            acc = c["match"] / denom if denom else 0.0
            print(
                f"  {statement:20s} rows={denom:4d} match={c['match']:4d} "
                f"diff={c['mismatch']:3d} miss={c['missing']:3d} "
                f"label_unmapped={c['unmapped_label']:3d} value_acc={acc:.1%}"
            )
            for key in ("aligned", "match", "mismatch", "missing", "unmapped_label"):
                totals[key] += c[key]
        for example in report["examples"]:
            print("   ", example)

    denom = totals["match"] + totals["mismatch"] + totals["missing"]
    print("\nTOTAL")
    print(f"  comparable cells : {denom}")
    print(f"  exact match      : {totals['match']} ({totals['match'] / denom:.1%})" if denom else "  no cells")
    print(f"  value mismatch   : {totals['mismatch']}")
    print(f"  missing in reader: {totals['missing']}")
    print(f"  labels not in taxonomy: {totals['unmapped_label']}")


if __name__ == "__main__":
    main()
