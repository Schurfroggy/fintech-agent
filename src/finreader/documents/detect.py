"""Cheap, deterministic heuristics for cover-page metadata.

Every heuristic returns its own provenance string so the Reader can say *how* it
guessed instead of pretending the value was tagged.
"""

from __future__ import annotations

import re
from datetime import date

from ..extraction.numbers import detect_currency, detect_scale, parse_dates

_CORP_SUFFIX = re.compile(
    r"(INC|INCORPORATED|CORP|CORPORATION|COMPANY|CO|LTD|LIMITED|PLC|LLC|L\.P\.|GROUP|HOLDINGS?|"
    r"NV|N\.V\.|SA|S\.A\.|AG|SE|BHD|PTE|BERHAD)\.?$",
    re.I,
)
_JUNK_PREFIXES = (
    "united states",
    "securities and exchange",
    "washington",
    "form ",
    "commission file",
    "annual report",
    "table of contents",
)

_FISCAL_RE = re.compile(
    r"(?:fiscal\s+year|year|period)\s+ended\s+(.+?)(?:\n|$)",
    re.I,
)


def guess_form_type(text: str) -> str | None:
    head = (text or "")[:6000]
    if re.search(r"\bFORM\s+10-K\b", head, re.I) or re.search(r"\bANNUAL REPORT\b", head, re.I):
        return "10-K"
    if re.search(r"\bFORM\s+10-Q\b", head, re.I):
        return "10-Q"
    if re.search(r"\bFORM\s+20-F\b", head, re.I):
        return "20-F"
    return None


def guess_period(text: str) -> tuple[date, str] | None:
    """Return (period_end, label) from cover text."""
    head = (text or "")[:8000]
    for m in _FISCAL_RE.finditer(head):
        dates = parse_dates(m.group(1))
        if dates:
            d = dates[0]
            return d, f"FY{d.year}"
    dates = parse_dates(head)
    if dates:
        d = dates[0]
        return d, f"FY{d.year}"
    return None


def _clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip(" .,:;|")


def guess_company_name(text: str) -> tuple[str | None, str | None]:
    """Best-effort registrant name from the cover pages."""
    lines = [_clean_line(x) for x in (text or "").splitlines()]
    lines = [x for x in lines if x]

    for i, line in enumerate(lines[:120]):
        if "exact name of registrant" in line.lower():
            # SEC covers put the registrant name either just above or just below.
            for cand in ([lines[i - 1]] if i > 0 else []) + lines[i + 1 : i + 4]:
                if cand and not _is_junk(cand) and not _CORP_SUFFIX.search(cand) is None:
                    return cand, "cover:exact name of registrant"
            for cand in ([lines[i - 1]] if i > 0 else []) + lines[i + 1 : i + 4]:
                if cand and not _is_junk(cand):
                    return cand, "cover:exact name of registrant"

    for line in lines[:120]:
        if len(line) < 4 or len(line) > 80 or _is_junk(line):
            continue
        if _CORP_SUFFIX.search(line):
            return line, "cover:corporate suffix heuristic"

    return None, None


def _is_junk(line: str) -> bool:
    low = line.lower()
    if any(low.startswith(p) for p in _JUNK_PREFIXES):
        return True
    if re.fullmatch(r"[\d\W]+", line):
        return True
    return False


def guess_currency_and_scale(text: str) -> tuple[str | None, int | None]:
    head = (text or "")[:20000]
    currency = detect_currency(head)
    scale = detect_scale(head)
    if currency is None and re.search(r"\bUSD\b|\bU\.S\.\s*dollars?\b", head, re.I):
        currency = "USD"
    return currency, scale


__all__ = ["guess_company_name", "guess_currency_and_scale", "guess_form_type", "guess_period"]
