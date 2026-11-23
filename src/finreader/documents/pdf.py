"""PDF loading and parsing (text layer only; OCR is an explicit, pluggable step)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pdfplumber

from ..models import DocumentFormat, DocumentMeta
from .detect import guess_company_name, guess_period, guess_form_type, guess_currency_and_scale
from .ir import PageDoc, ParsedDocument, TableRegion, TextLine, Word

_ROMAN = "ivxlcdm"


class DocumentLoadError(RuntimeError):
    """Raised when a file cannot be opened at all (not a partial parse failure)."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _group_lines(words: list[dict], page_number: int, tol: float = 2.5) -> list[TextLine]:
    """Cluster pdfplumber words into visual rows (top-coordinate clustering)."""
    if not words:
        return []
    ordered = sorted(words, key=lambda w: (round(w["top"], 1), w["x0"]))
    clusters: list[list[dict]] = []
    for w in ordered:
        if not clusters:
            clusters.append([w])
            continue
        last = clusters[-1]
        center = sum((x["top"] + x["bottom"]) / 2 for x in last) / len(last)
        if abs((w["top"] + w["bottom"]) / 2 - center) <= tol:
            last.append(w)
        else:
            clusters.append([w])

    lines: list[TextLine] = []
    for idx, cluster in enumerate(clusters):
        cluster.sort(key=lambda w: w["x0"])
        ws = [
            Word(text=w["text"], x0=float(w["x0"]), top=float(w["top"]), x1=float(w["x1"]), bottom=float(w["bottom"]))
            for w in cluster
        ]
        text = _join_words(ws)
        lines.append(
            TextLine(
                page=page_number,
                line_index=idx,
                text=text,
                words=ws,
                top=min(w.top for w in ws),
                bottom=max(w.bottom for w in ws),
            )
        )
    return lines


def _join_words(words: list[Word]) -> str:
    """Join words into a line, inserting a space only where the gap is real.

    pdfplumber already splits on whitespace (x_tolerance=3pt), so any non-trivial
    horizontal gap between consecutive words is a space.
    """
    parts: list[str] = []
    prev: Word | None = None
    for w in words:
        if prev is None:
            parts.append(w.text)
        else:
            gap = w.x0 - prev.x1
            parts.append((" " if gap > 2.0 else "") + w.text)
        prev = w
    return "".join(parts)


def _tables_from_page(page, table_strategy: str = "lines") -> list[TableRegion]:
    tables: list[TableRegion] = []
    settings = None
    if table_strategy == "text":
        settings = {"vertical_strategy": "text", "horizontal_strategy": "text"}
    try:
        found = page.find_tables(table_settings=settings) if settings else page.find_tables()
    except Exception:  # pragma: no cover - pdfplumber internals vary by PDF
        return tables
    for idx, t in enumerate(found):
        try:
            rows = t.extract()
        except Exception:  # pragma: no cover
            continue
        if not rows:
            continue
        cleaned = [["" if c is None else str(c).strip() for c in row] for row in rows]
        tables.append(
            TableRegion(
                table_id=f"p{page.page_number}_t{idx + 1}",
                page=page.page_number,
                bbox=(float(t.bbox[0]), float(t.bbox[1]), float(t.bbox[2]), float(t.bbox[3])),
                rows=cleaned,
                method="pdfplumber.find_tables",
            )
        )
    return tables


def is_scanned_page(text: str) -> bool:
    stripped = re.sub(r"[^A-Za-z0-9]", "", text or "")
    return len(stripped) < 40


def load_meta(path: str | Path, max_hint_pages: int = 3) -> DocumentMeta:
    p = Path(path)
    if not p.exists():
        raise DocumentLoadError(f"file not found: {p}")
    meta = DocumentMeta(
        file=p.name,
        format=DocumentFormat.PDF,
        file_size_bytes=p.stat().st_size,
        sha256=sha256_file(p),
    )
    try:
        with pdfplumber.open(p) as pdf:
            meta.page_count = len(pdf.pages)
            hint_pages = pdf.pages[:max_hint_pages]
            texts = [(pg.extract_text() or "") for pg in hint_pages]
            first_texts = "\n".join(texts)
            meta.is_scanned = bool(texts) and all(is_scanned_page(t) for t in texts)
            meta.title = pdf.metadata.get("Title") if pdf.metadata else None
            meta.language = None
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).lower()
        if "password" in msg or "encrypt" in msg:
            meta.is_encrypted = True
            meta.warnings.append("PDF is encrypted; decryption is not implemented in the MVP.")
            return meta
        raise DocumentLoadError(f"cannot open PDF: {exc}") from exc

    meta.form_type = guess_form_type(first_texts)
    meta.company_name, meta.company_name_source = guess_company_name(first_texts)
    period = guess_period(first_texts)
    if period:
        meta.period_end = period[0]
        meta.fiscal_period = period[1]
        meta.fiscal_year = period[0].year
    meta.currency_hint, meta.scale_hint = guess_currency_and_scale(first_texts)
    if meta.page_count and meta.page_count > 400:
        meta.warnings.append("large document (>400 pages): full parse may be slow")
    return meta


def parse_pdf(
    path: str | Path,
    meta: DocumentMeta | None = None,
    max_pages: int | None = None,
    *,
    line_tolerance: float = 2.5,
    table_strategy: str = "lines",
) -> ParsedDocument:
    p = Path(path)
    meta = meta or load_meta(p)
    if meta.is_encrypted:
        return ParsedDocument(meta=meta, notes=["encrypted: no parse attempted"])
    pages: list[PageDoc] = []
    with pdfplumber.open(p) as pdf:
        for page in pdf.pages:
            if max_pages and page.page_number > max_pages:
                break
            try:
                text = page.extract_text() or ""
            except Exception:  # noqa: BLE001
                text = ""
            try:
                words = page.extract_words(use_text_flow=False, keep_blank_chars=False)
            except Exception:  # noqa: BLE001
                words = []
            lines = _group_lines(words, page.page_number, tol=line_tolerance)
            doc = PageDoc(
                number=page.page_number,
                width=float(page.width),
                height=float(page.height),
                text=text,
                lines=lines,
                is_scanned=is_scanned_page(text),
            )
            doc.tables = _tables_from_page(page, table_strategy=table_strategy)
            pages.append(doc)

    parsed = ParsedDocument(meta=meta, pages=pages)
    parsed.scale_hint = meta.scale_hint
    parsed.currency_hint = meta.currency_hint
    if pages and all(pg.is_scanned for pg in pages[:3]):
        parsed.notes.append("scanned PDF detected: OCR adapter required before extraction")
    return parsed


def iter_page_lines(parsed: ParsedDocument) -> Iterable[TextLine]:
    for page in parsed.pages:
        yield from page.lines


__all__ = [
    "DocumentLoadError",
    "is_scanned_page",
    "iter_page_lines",
    "load_meta",
    "parse_pdf",
    "sha256_file",
]
