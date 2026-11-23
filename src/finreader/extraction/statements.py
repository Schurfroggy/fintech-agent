"""Statement locating: find the three primary statements and read their headers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from ..documents.ir import AmountCell, PageDoc, ParsedDocument, ReportPeriod, Row, StatementBlock
from ..models import ConsolidationScope, PeriodType, StatementType
from .numbers import detect_currency, detect_scale, parse_dates, parse_years
from .rows import rows_from_page, rows_from_table, useful_rows

TITLE_PATTERNS: dict[StatementType, list[re.Pattern[str]]] = {
    StatementType.BALANCE_SHEET: [
        re.compile(r"\bconsolidated\s+balance\s+sheets?\b", re.I),
        re.compile(r"\bbalance\s+sheets?\b", re.I),
        re.compile(r"\bstatements?\s+of\s+financial\s+position\b", re.I),
        re.compile(r"\bstatements?\s+of\s+financial\s+condition\b", re.I),
    ],
    StatementType.INCOME_STATEMENT: [
        re.compile(r"\bconsolidated\s+statements?\s+of\s+operations\b", re.I),
        re.compile(r"\bstatements?\s+of\s+operations\b", re.I),
        re.compile(r"\bconsolidated\s+statements?\s+of\s+income\b", re.I),
        re.compile(r"\bstatements?\s+of\s+income\b", re.I),
        re.compile(r"\bincome\s+statements?\b", re.I),
        re.compile(r"\bstatements?\s+of\s+earnings\b", re.I),
    ],
    StatementType.CASH_FLOW_STATEMENT: [
        re.compile(r"\bconsolidated\s+statements?\s+of\s+cash\s+flows?\b", re.I),
        re.compile(r"\bstatements?\s+of\s+cash\s+flows?\b", re.I),
        re.compile(r"\bconsolidated\s+cash\s+flow\s+statements?\b", re.I),
        re.compile(r"\bcash\s+flow\s+statements?\b", re.I),
    ],
}

_DISQUALIFIERS = (
    "notes to",
    "the accompanying notes",
    "index to",
    "report of independent",
    "management's discussion",
    "selected financial data",
)
_STOP_LINE = re.compile(r"see\s+accompanying\s+notes|the\s+accompanying\s+notes\s+are\s+an\s+integral", re.I)


@dataclass
class TitleHit:
    statement: StatementType
    page: int
    line_index: int
    text: str
    score: float


def find_titles(parsed: ParsedDocument) -> list[TitleHit]:
    hits: list[TitleHit] = []
    for page in parsed.pages:
        for line in page.lines:
            text = line.text.strip()
            if not text or len(text) > 120:
                continue
            low = text.lower()
            if any(d in low for d in _DISQUALIFIERS):
                continue
            for statement, patterns in TITLE_PATTERNS.items():
                if not any(p.search(text) for p in patterns):
                    continue
                # Prefer concise, caps-heavy headings ("CONSOLIDATED BALANCE SHEETS").
                score = 1.0
                if "consolidated" in low:
                    score += 0.3
                letters = [c for c in text if c.isalpha()]
                if letters and sum(1 for c in letters if c.isupper()) / len(letters) > 0.8:
                    score += 0.2
                if len(text) <= 70:
                    score += 0.1
                if re.search(r"\d", text):
                    score -= 0.3
                hits.append(TitleHit(statement, page.number, line.line_index, text, round(score, 3)))
                break
    hits.sort(key=lambda h: (h.page, h.line_index, -h.score))
    return hits


def _page_rows(page: PageDoc, prefer_tables: bool = False) -> list[Row]:
    text_rows = useful_rows(rows_from_page(page))
    if len(text_rows) >= 4 and not prefer_tables:
        return text_rows
    table_rows: list[Row] = []
    for table in page.tables:
        table_rows.extend(useful_rows(rows_from_table(table)))
    return table_rows if len(table_rows) > len(text_rows) else text_rows


def _mode_column_count(rows: list[Row]) -> int:
    counts = [len(r.amounts) for r in rows if r.amounts]
    if not counts:
        return 0
    return max(set(counts), key=counts.count)


def _cluster_centers(values: list[float], tol: float = 18.0) -> list[float]:
    if not values:
        return []
    ordered = sorted(values)
    clusters: list[list[float]] = [[ordered[0]]]
    for v in ordered[1:]:
        if v - clusters[-1][-1] <= tol:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    return [sum(c) / len(c) for c in clusters]


def _assign_columns(rows: list[Row], n_columns: int) -> list[float]:
    """Assign ``column_index`` to every amount; return column centers (left->right).

    Columns are inferred from the amount x-positions, not from header text: the
    largest gaps between sorted positions separate the columns. This is robust to
    left- or right-aligned figures and to ragged label widths.
    """
    if not n_columns:
        n_columns = 1
    if any(a.column_index is not None for r in rows for a in r.amounts):
        max_idx = max((a.column_index or 0) for r in rows for a in r.amounts)
        return [float(i) for i in range(max_idx + 1)]

    xs = sorted(a.x_center for r in rows for a in r.amounts if a.x_center is not None)
    if not xs:
        return []
    unique: list[float] = []
    for x in xs:
        if not unique or x - unique[-1] > 2.0:
            unique.append(x)

    k = min(n_columns, len(unique))
    gaps = sorted(
        ((unique[i + 1] - unique[i], (unique[i] + unique[i + 1]) / 2) for i in range(len(unique) - 1)),
        key=lambda t: -t[0],
    )
    boundaries = sorted(b for _gap, b in gaps[: max(k - 1, 0)])

    for row in rows:
        for amount in row.amounts:
            if amount.x_center is None:
                amount.column_index = 0
                continue
            amount.column_index = sum(1 for b in boundaries if b < amount.x_center)
    centers = [0.0] * k
    for row in rows:
        for amount in row.amounts:
            idx = min(amount.column_index or 0, k - 1)
            centers[idx] = centers[idx] if centers[idx] else amount.x_center or 0.0
    return centers


def _resolve_periods(
    statement: StatementType,
    header_text: str,
    n_columns: int,
    doc_period_end: date | None,
) -> tuple[list[ReportPeriod], list[str]]:
    notes: list[str] = []
    if n_columns <= 0:
        return [], ["no amount columns detected"]

    dates = parse_dates(header_text)
    years = [y for _pos, y in parse_years(header_text)]

    ends: list[date] = []
    if len(dates) >= n_columns:
        ends = dates[:n_columns]
    elif years:
        anchor = doc_period_end
        for y in years[:n_columns]:
            if anchor is not None:
                ends.append(date(y, anchor.month, anchor.day))
            else:
                ends.append(date(y, 12, 31))
                notes.append("period month/day assumed 12-31 (no fiscal-year date found)")
    if len(ends) < n_columns and doc_period_end is not None:
        while len(ends) < n_columns:
            back = len(ends)
            y = doc_period_end.year - back
            ends.append(date(y, doc_period_end.month, doc_period_end.day))
        notes.append("comparative period derived by subtracting years from document period end")

    periods: list[ReportPeriod] = []
    for i, end in enumerate(ends):
        if statement is StatementType.BALANCE_SHEET:
            periods.append(
                ReportPeriod(
                    period_type=PeriodType.INSTANT,
                    period_end=end,
                    fiscal_year=end.year,
                    label=end.isoformat(),
                    is_primary=(i == 0),
                )
            )
        else:
            start = date(end.year - 1, end.month, end.day) + timedelta(days=1)
            periods.append(
                ReportPeriod(
                    period_type=PeriodType.DURATION,
                    period_start=start,
                    period_end=end,
                    fiscal_year=end.year,
                    label=f"FY{end.year}",
                    is_primary=(i == 0),
                )
            )
    return periods, notes


def _scope_from_title(title: str) -> ConsolidationScope:
    low = title.lower()
    if "parent company" in low or "parent-only" in low:
        return ConsolidationScope.PARENT_ONLY
    if "consolidated" in low:
        return ConsolidationScope.CONSOLIDATED
    return ConsolidationScope.UNKNOWN


def build_blocks(parsed: ParsedDocument, prefer_tables: bool = False) -> list[StatementBlock]:
    hits = find_titles(parsed)
    if not hits:
        return []

    pages = {p.number: p for p in parsed.pages}
    rows_cache: dict[int, list[Row]] = {}

    def page_rows(n: int) -> list[Row]:
        if n not in rows_cache:
            pg = pages.get(n)
            rows_cache[n] = _page_rows(pg, prefer_tables) if pg else []
        return rows_cache[n]

    chosen: dict[StatementType, TitleHit] = {}
    for hit in hits:
        best = chosen.get(hit.statement)
        if best is None or hit.score > best.score:
            chosen[hit.statement] = hit

    blocks: list[StatementBlock] = []
    for statement, hit in chosen.items():
        page_rows_list = [
            r for r in page_rows(hit.page) if (r.line_index or 0) > hit.line_index
        ]
        block_rows: list[Row] = list(page_rows_list)
        last_page = hit.page
        page_text = pages[hit.page].text

        # A statement may continue on the next page, but never across another heading.
        next_page_has_title = any(h.page == hit.page + 1 for h in hits)
        if (
            not _STOP_LINE.search(page_text)
            and hit.page + 1 in pages
            and not next_page_has_title
            and len(block_rows) >= 8
        ):
            nxt = pages[hit.page + 1]
            stop_idx = next(
                (ln.line_index for ln in nxt.lines if _STOP_LINE.search(ln.text)),
                None,
            )
            for row in page_rows(hit.page + 1):
                if stop_idx is not None and (row.line_index or 0) >= stop_idx:
                    break
                block_rows.append(row)
            last_page = hit.page + 1

        # Strip trailing non-data text (notes paragraphs) once amounts stop.
        trimmed: list[Row] = []
        for row in block_rows:
            if not row.amounts and len(trimmed) > 5:
                break
            trimmed.append(row)
        block_rows = trimmed

        n_cols = _mode_column_count(block_rows)
        _assign_columns(block_rows, n_cols)

        header_lines: list[str] = []
        first_amount_row = next((r for r in block_rows if r.amounts), None)
        if first_amount_row and first_amount_row.line_index is not None:
            for line in pages[hit.page].lines[hit.line_index + 1 : first_amount_row.line_index]:
                header_lines.append(line.text)
        if not header_lines:
            # Header may be above the first amount row, on the same page.
            for line in pages[hit.page].lines[hit.line_index + 1 : hit.line_index + 12]:
                header_lines.append(line.text)
        header_text = " ".join(header_lines) + " " + hit.text

        scale = detect_scale(header_text) or parsed.scale_hint
        currency = detect_currency(header_text) or parsed.currency_hint
        notes: list[str] = []
        if scale not in (None, 1):
            notes.append(f"scale {scale} from header text")
        elif scale is None:
            scale = 1
            notes.append("no unit scale found; assuming 1")

        periods, period_notes = _resolve_periods(statement, header_text, n_cols, parsed.meta.period_end)
        notes.extend(period_notes)

        blocks.append(
            StatementBlock(
                statement=statement,
                title=hit.text,
                page_start=hit.page,
                page_end=last_page,
                rows=block_rows,
                periods=periods,
                currency=currency,
                scale=scale,
                scope=_scope_from_title(hit.text),
                unit_label=header_text[:200] if header_text else None,
                confidence=min(0.95, 0.6 + 0.1 * hit.score),
                method="pdf:tables" if prefer_tables else "pdf:title-regex+text-rows",
                table_ids=sorted({r.table_id for r in block_rows if r.table_id}),
                header_lines=[h for h in header_lines if h],
                notes=notes,
            )
        )
    blocks.sort(key=lambda b: (b.page_start, b.statement.value))
    return blocks


__all__ = ["StatementBlock", "TitleHit", "build_blocks", "find_titles"]


def infer_blocks_from_content(
    parsed: ParsedDocument,
    mapper,
    covered_pages: set[int],
    min_rows: int = 4,
    min_share: float = 0.5,
) -> list[StatementBlock]:
    """Find statements on pages with no recognised heading.

    Instead of trusting a title we trust the *content*: a page whose rows map to
    one statement's canonical concepts far more often than to the other two is
    that statement. Used by the agent's ``content_classify`` action.
    """
    from collections import Counter

    blocks: list[StatementBlock] = []
    for page in parsed.pages:
        if page.number in covered_pages:
            continue
        rows = useful_rows(rows_from_page(page))
        if len(rows) < min_rows:
            continue
        counts: Counter = Counter()
        for row in rows:
            for statement in (StatementType.BALANCE_SHEET, StatementType.INCOME_STATEMENT, StatementType.CASH_FLOW_STATEMENT):
                if mapper.map_label(row.label, statement).canonical_name:
                    counts[statement] += 1
                    break
        if not counts:
            continue
        statement, hits = counts.most_common(1)[0]
        if hits < min_rows or hits / len(rows) < min_share:
            continue

        first_row = next((r for r in rows if r.line_index is not None), None)
        header_lines: list[str] = []
        if first_row is not None:
            for line in page.lines[: first_row.line_index]:
                header_lines.append(line.text)
        header_text = " ".join(header_lines)

        n_cols = _mode_column_count(rows)
        _assign_columns(rows, n_cols)
        periods, notes = _resolve_periods(statement, header_text, n_cols, parsed.meta.period_end)
        if not periods:
            continue
        blocks.append(
            StatementBlock(
                statement=statement,
                title=f"UNTITLED {statement.value} (p{page.number})",
                page_start=page.number,
                page_end=page.number,
                rows=rows,
                periods=periods,
                currency=detect_currency(header_text) or parsed.currency_hint,
                scale=detect_scale(header_text) or parsed.scale_hint or 1,
                scope=ConsolidationScope.CONSOLIDATED,
                confidence=0.6,
                method="pdf:content-inference",
                header_lines=header_lines,
                notes=["statement located by content, no heading found"] + notes,
            )
        )
    return blocks
