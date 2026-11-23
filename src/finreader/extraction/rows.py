"""Turn PDF pages (text rows and detected tables) into a uniform ``Row`` list."""

from __future__ import annotations

from ..documents.ir import AmountCell, PageDoc, Row, TableRegion
from ..models import ValueStatus
from .numbers import looks_like_amount, parse_amount

_CURRENCY_ONLY = {"$", "us$", "%", "\u00a5", "\u20ac", "\u00a3"}


def _is_amount_word(word: str) -> bool:
    w = word.strip()
    if w.lower() in _CURRENCY_ONLY:
        return False
    return looks_like_amount(w)


def rows_from_page(page: PageDoc) -> list[Row]:
    """Group each visual text line into (label, amounts) using x positions."""
    rows: list[Row] = []
    min_amount_x = page.width * 0.40
    pending_label: str | None = None
    pending_line = None

    for line in page.lines:
        words = [w for w in line.words if w.text.strip()]
        if not words:
            continue
        # merge "$" + "1,234" style splits
        merged: list[tuple[str, float, float, float, float]] = []
        i = 0
        while i < len(words):
            w = words[i]
            if w.text.strip().lower() in _CURRENCY_ONLY and i + 1 < len(words) and looks_like_amount(words[i + 1].text):
                nxt = words[i + 1]
                merged.append((f"{w.text}{nxt.text}", w.x0, w.top, nxt.x1, nxt.bottom))
                i += 2
                continue
            merged.append((w.text, w.x0, w.top, w.x1, w.bottom))
            i += 1

        amount_tokens = [m for m in merged if _is_amount_word(m[0]) and m[1] >= min_amount_x]
        if not amount_tokens:
            text = " ".join(m[0] for m in merged).strip()
            if text:
                pending_label = text
                pending_line = line
            continue

        first_x = min(m[1] for m in amount_tokens)
        label_words = [m[0] for m in merged if m[3] <= first_x + 1.0 and m[0] not in {a[0] for a in amount_tokens}]
        label = " ".join(label_words).strip(" .:|\u2014-")
        if not label and pending_label:
            label = pending_label
            pending_label = None
        if not label:
            continue
        # A label that looks like a page header/notes reference is not a line item.
        if len(label) < 2 or label.lower().startswith(("see accompanying", "the accompanying notes")):
            continue

        amounts: list[AmountCell] = []
        for text, x0, top, x1, bottom in amount_tokens:
            parsed = parse_amount(text)
            if not parsed.ok:
                continue
            status = (
                ValueStatus.NOT_APPLICABLE
                if parsed.is_not_applicable
                else (ValueStatus.PRESENT if parsed.value is not None else ValueStatus.AMBIGUOUS)
            )
            amounts.append(
                AmountCell(
                    text=text,
                    value=parsed.value,
                    status=status,
                    x_center=(x0 + x1) / 2,
                    bbox=(x0, top, x1, bottom),
                    note=parsed.note,
                )
            )
        if not amounts:
            # An all-dash line still matters: it says "not applicable".
            continue
        full_text = " ".join(m[0] for m in merged)
        rows.append(
            Row(
                row_index=len(rows),
                page=page.number,
                label=label,
                amounts=amounts,
                text=full_text,
                bbox=(min(m[1] for m in merged), min(m[2] for m in merged), max(m[3] for m in merged), max(m[4] for m in merged)),
                line_index=line.line_index,
            )
        )
        pending_label = None
    return rows


def rows_from_table(table: TableRegion) -> list[Row]:
    rows: list[Row] = []
    for idx, cells in enumerate(table.rows):
        cleaned = [c for c in cells]
        if not any(c.strip() for c in cleaned):
            continue
        label = ""
        label_idx = None
        for j, cell in enumerate(cleaned):
            if cell.strip():
                label = cell.strip()
                label_idx = j
                break
        if not label:
            continue
        amounts: list[AmountCell] = []
        for j, cell in enumerate(cleaned):
            if j == label_idx or not cell.strip():
                continue
            if not looks_like_amount(cell):
                continue
            parsed = parse_amount(cell)
            if not parsed.ok:
                continue
            status = (
                ValueStatus.NOT_APPLICABLE
                if parsed.is_not_applicable
                else (ValueStatus.PRESENT if parsed.value is not None else ValueStatus.AMBIGUOUS)
            )
            amounts.append(
                AmountCell(
                    text=cell.strip(),
                    value=parsed.value,
                    status=status,
                    column_index=j,
                    note=parsed.note,
                )
            )
        rows.append(
            Row(
                row_index=idx,
                page=table.page,
                label=label,
                amounts=amounts,
                text=" | ".join(c for c in cleaned if c.strip()),
                bbox=table.bbox,
                table_id=table.table_id,
            )
        )
    return rows


def useful_rows(rows: list[Row]) -> list[Row]:
    return [r for r in rows if r.amounts]


__all__ = ["rows_from_page", "rows_from_table", "useful_rows"]
