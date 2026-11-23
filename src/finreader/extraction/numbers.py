"""Deterministic amount / unit / date parsing. No LLM here, on purpose."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

# Tokens that mean "not applicable" (printed dash, nil, n/a). Note: a printed 0
# is NOT in this set - 0 is a real value and must stay distinguishable.
_DASH_TOKENS = {"-", "--", "---", "\u2013", "\u2014", "\u2212", "n/a", "na", "nm", "*", "nil", "none"}
_CURRENCY_SYMBOLS = {
    "us$": "USD",
    "$": "USD",
    "usd": "USD",
    "hk$": "HKD",
    "hkd": "HKD",
    "s$": "SGD",
    "sgd": "SGD",
    "\u00a5": "CNY",
    "\uffe5": "CNY",
    "rmb": "CNY",
    "cny": "CNY",
    "\u20ac": "EUR",
    "eur": "EUR",
    "\u00a3": "GBP",
    "gbp": "GBP",
    "\u20b9": "INR",
}
_SCALE_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"\bin\s+billions?\b", re.I), 1_000_000_000),
    (re.compile(r"\bin\s+millions?\b", re.I), 1_000_000),
    (re.compile(r"\bin\s+thousands?\b", re.I), 1_000),
    (re.compile(r"\bamounts?\s+in\s+millions?\b", re.I), 1_000_000),
    (re.compile(r"\$[’']?000\s+s\b", re.I), 1_000),
    (re.compile(r"\bin\s+\u4e07\s*yuan", re.I), 10_000),
]
_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
_DATE_MDY = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.?\s+(\d{1,2}),?\s+(\d{4})\b",
    re.I,
)
_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_YEAR = re.compile(r"\b(19|20)\d{2}\b")


@dataclass(frozen=True)
class ParsedNumber:
    raw: str
    ok: bool
    value: Decimal | None = None
    negative: bool = False
    is_not_applicable: bool = False
    is_percent: bool = False
    currency_symbol: str | None = None
    note: str | None = None

    @property
    def currency_code(self) -> str | None:
        if self.currency_symbol is None:
            return None
        return _CURRENCY_SYMBOLS.get(self.currency_symbol.lower())


def _strip_currency(text: str) -> tuple[str, str | None]:
    s = text.strip()
    symbol: str | None = None
    m = re.match(r"^(US\$|HK\$|S\$|\$|USD|HKD|SGD|RMB|CNY|EUR|GBP|\u00a5|\uffe5|\u20ac|\u00a3|\u20b9)\s*", s, re.I)
    if m:
        symbol = m.group(1)
        s = s[m.end():]
    return s, symbol


def parse_amount(text: str) -> ParsedNumber:
    """Parse one printed amount cell.

    ``"(1,234)"`` -> -1234, ``"—"`` -> not applicable, ``"0"`` -> Decimal("0").
    """
    raw = text
    s = (text or "").strip()
    s = s.replace("\u00a0", " ").replace("\u2212", "-")
    if not s:
        return ParsedNumber(raw=raw, ok=False, note="empty")
    low = s.lower().strip(" .:,;")
    if low in _DASH_TOKENS:
        return ParsedNumber(raw=raw, ok=True, is_not_applicable=True, note="dash/nil token")

    s, symbol = _strip_currency(s)
    negative = False
    # Parentheses = negative. Trailing footnote markers inside parens are stripped
    # before this check by the caller (row parser), so parens here mean sign.
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    s = s.strip()
    if s.endswith("%"):
        s = s[:-1].strip()
        percent = True
    else:
        percent = False
    # Trailing footnote digit glued to the number, e.g. "1,234(1)" is handled by caller.
    s = s.replace(",", "").replace(" ", "")
    if s in {"", "-", "\u2013", "\u2014"}:
        return ParsedNumber(raw=raw, ok=True, is_not_applicable=True, note="dash/nil token")
    try:
        value = Decimal(s)
    except InvalidOperation:
        return ParsedNumber(raw=raw, ok=False, note=f"not numeric: {text!r}")
    if not value.is_finite():
        return ParsedNumber(raw=raw, ok=False, note="non-finite")
    if negative:
        value = -value
    return ParsedNumber(
        raw=raw,
        ok=True,
        value=value,
        negative=negative,
        is_percent=percent,
        currency_symbol=symbol,
    )


def looks_like_amount(text: str) -> bool:
    """Cheap predicate used to separate amounts from label words."""
    t = (text or "").strip()
    if not t:
        return False
    if t.lower() in _DASH_TOKENS:
        return True
    t2, _ = _strip_currency(t)
    t2 = t2.strip()
    if t2.startswith("(") and t2.endswith(")"):
        t2 = t2[1:-1]
    t2 = t2.rstrip("%")
    t2 = t2.replace(",", "").strip()
    return bool(re.fullmatch(r"-?\d+(\.\d+)?", t2))


def detect_scale(text: str) -> int | None:
    for pattern, scale in _SCALE_PATTERNS:
        if pattern.search(text or ""):
            return scale
    return None


def detect_currency(text: str) -> str | None:
    if not text:
        return None
    m = re.search(
        r"(US\$|HK\$|S\$|\$|USD|HKD|SGD|RMB|CNY|EUR|GBP|\u00a5|\uffe5|\u20ac|\u00a3|\u20b9)",
        text,
        re.I,
    )
    if not m:
        return None
    return _CURRENCY_SYMBOLS.get(m.group(1).lower())


def parse_dates(text: str) -> list[date]:
    """Find explicit dates in a header line, in order of appearance."""
    out: list[tuple[int, date]] = []
    for m in _DATE_MDY.finditer(text or ""):
        month = _MONTHS.get(m.group(1).lower().rstrip("."))
        if not month:
            continue
        try:
            d = date(int(m.group(3)), month, int(m.group(2)))
        except ValueError:
            continue
        out.append((m.start(), d))
    for m in _DATE_ISO.finditer(text or ""):
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        out.append((m.start(), d))
    out.sort(key=lambda t: t[0])
    return [d for _, d in out]


def parse_years(text: str) -> list[tuple[int, int]]:
    """Return ``(position, year)`` pairs for header lines like '2025 2024'."""
    return [(m.start(), int(m.group(0))) for m in _YEAR.finditer(text or "")]


def scale_value(value: Decimal | None, scale: int) -> Decimal | None:
    if value is None:
        return None
    if scale == 1:
        return value
    return value * Decimal(scale)


__all__ = [
    "ParsedNumber",
    "detect_currency",
    "detect_scale",
    "looks_like_amount",
    "parse_amount",
    "parse_dates",
    "parse_years",
    "scale_value",
]
