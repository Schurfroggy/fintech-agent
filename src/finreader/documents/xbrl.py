"""XBRL parsing: plain instance documents and inline XBRL (iXBRL) in HTML.

Deterministic: we extract facts, contexts, units and dimensions verbatim. We do
*not* run the full XBRL DTS calculation/Linkbase machinery here (that is what
Arelle is for, see ``xbrl_arelle.py``), so statement allocation falls back to a
transparent concept-name heuristic that records its own confidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterator

from lxml import etree

from ..models import DocumentFormat, DocumentMeta, PeriodType, StatementType, ValueStatus
from .ir import ParsedDocument, RawXbrlFact
from .pdf import sha256_file

XBRLI = "http://www.xbrl.org/2003/instance"
XBRLDI = "http://xbrl.org/2006/xbrldi"
IXBRL = "http://www.xbrl.org/2013/inlineXBRL"
IXBRL_11 = "http://www.xbrl.org/2008/inlineXBRL"
XLINK = "http://www.w3.org/1999/xlink"

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


class XbrlParseError(RuntimeError):
    pass


@dataclass
class XbrlContext:
    context_id: str
    entity: str | None = None
    period_type: PeriodType = PeriodType.INSTANT
    start: date | None = None
    end: date | None = None
    dimensions: dict[str, str] = field(default_factory=dict)


@dataclass
class XbrlUnit:
    unit_id: str
    measure: str | None = None
    numerator: str | None = None
    denominator: str | None = None

    @property
    def currency(self) -> str | None:
        raw = self.measure or self.numerator or ""
        if ":" in raw:
            prefix, local = raw.split(":", 1)
            if prefix.lower() in {"iso4217", "currency"}:
                return local.upper()
            return local
        return raw.upper() if raw else None


def detect_format(path: str | Path) -> DocumentFormat:
    data = Path(path).read_bytes()[:200_000]
    head = data[:4096].lower()
    if b"ix:nonfraction" in data.lower() or b"inlinexbrl" in head:
        return DocumentFormat.IXBRL
    if b"<xbrli:xbrl" in head or b"xbrl.org/2003/instance" in head or b"<xbrl" in head:
        return DocumentFormat.XBRL_INSTANCE
    if head.lstrip().startswith(b"<?xml") and b"xbrl" in head:
        return DocumentFormat.XBRL_INSTANCE
    return DocumentFormat.UNKNOWN


def _parse_date(text: str | None) -> date | None:
    if not text:
        return None
    t = text.strip()[:10]
    if not _ISO_DATE.match(t):
        return None
    try:
        return date.fromisoformat(t)
    except ValueError:
        return None


def _prefix_map(root: etree._Element) -> dict[str, str]:
    nsmap: dict[str, str] = {}
    for el in root.iter():
        for prefix, uri in (el.nsmap or {}).items():
            if prefix and prefix not in nsmap:
                nsmap[prefix] = uri
        if len(nsmap) > 200:
            break
    return nsmap


def _uri_to_prefix(nsmap: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for prefix, uri in nsmap.items():
        out.setdefault(uri, prefix)
    return out


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag.split(":")[-1]


def _namespace(tag: str) -> str | None:
    if tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return None


# --------------------------------------------------------------------------- contexts
def _parse_contexts(root: etree._Element) -> dict[str, XbrlContext]:
    contexts: dict[str, XbrlContext] = {}
    for el in root.iter(f"{{{XBRLI}}}context"):
        cid = el.get("id")
        if not cid:
            continue
        entity = None
        ident = el.find(f".//{{{XBRLI}}}identifier")
        if ident is not None and ident.text:
            entity = ident.text.strip()
        start = end = None
        period_type = PeriodType.INSTANT
        inst = el.find(f".//{{{XBRLI}}}instant")
        if inst is not None:
            end = _parse_date(inst.text)
        else:
            s = el.find(f".//{{{XBRLI}}}startDate")
            e = el.find(f".//{{{XBRLI}}}endDate")
            start = _parse_date(s.text if s is not None else None)
            end = _parse_date(e.text if e is not None else None)
            if end is not None:
                period_type = PeriodType.DURATION
        dims: dict[str, str] = {}
        for member in el.iter(f"{{{XBRLDI}}}explicitMember"):
            dim = member.get("dimension")
            if dim and member.text:
                dims[dim.split(":")[-1]] = member.text.strip()
        for member in el.iter(f"{{{XBRLDI}}}typedMember"):
            dim = member.get("dimension")
            if dim:
                dims[dim.split(":")[-1]] = "typed"
        contexts[cid] = XbrlContext(
            context_id=cid,
            entity=entity,
            period_type=period_type,
            start=start,
            end=end,
            dimensions=dims,
        )
    return contexts


def _parse_units(root: etree._Element) -> dict[str, XbrlUnit]:
    units: dict[str, XbrlUnit] = {}
    for el in root.iter(f"{{{XBRLI}}}unit"):
        uid = el.get("id")
        if not uid:
            continue
        measures = [m.text.strip() for m in el.iter(f"{{{XBRLI}}}measure") if m.text]
        divide = el.find(f"{{{XBRLI}}}divide")
        if divide is not None:
            num = divide.find(f"{{{XBRLI}}}unitNumerator")
            den = divide.find(f"{{{XBRLI}}}unitDenominator")
            n = num.find(f"{{{XBRLI}}}measure") if num is not None else None
            d = den.find(f"{{{XBRLI}}}measure") if den is not None else None
            units[uid] = XbrlUnit(
                unit_id=uid,
                numerator=n.text.strip() if n is not None and n.text else None,
                denominator=d.text.strip() if d is not None and d.text else None,
            )
        else:
            units[uid] = XbrlUnit(unit_id=uid, measure=measures[0] if measures else None)
    return units


# ------------------------------------------------------------------------------ facts
def _parse_fact_text(text: str | None, scale: int, sign: str | None, is_nil: bool) -> tuple[Decimal | None, ValueStatus, str]:
    raw = (text or "").strip()
    if is_nil:
        return None, ValueStatus.MISSING, raw
    if not raw:
        return None, ValueStatus.MISSING, raw
    cleaned = raw.replace(",", "").replace("\u00a0", "").replace(" ", "")
    if cleaned in {"-", "\u2014", "\u2013"}:
        return None, ValueStatus.NOT_APPLICABLE, raw
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None, ValueStatus.AMBIGUOUS, raw
    if scale:
        value = value.scaleb(scale)
    if sign == "-":
        value = -value
    # Normalise 1.1698E+10 -> 11698000000 so the JSON contract stays plain decimal.
    value = Decimal(format(value, "f"))
    return value, ValueStatus.PRESENT, raw


def _iter_instance_facts(root: etree._Element, nsmap: dict[str, str]) -> Iterator[tuple[str, etree._Element]]:
    uri_prefix = _uri_to_prefix(nsmap)
    for child in root:
        tag = child.tag if isinstance(child.tag, str) else ""
        if not tag:
            continue
        ns = _namespace(tag)
        if ns in {XBRLI, XLINK, "http://www.w3.org/2001/XMLSchema-instance"}:
            continue
        if child.get("contextRef") is None:
            continue
        prefix = uri_prefix.get(ns or "", "ns")
        yield f"{prefix}:{_localname(tag)}", child


def _iter_inline_facts(root: etree._Element, nsmap: dict[str, str]) -> Iterator[tuple[str, etree._Element]]:
    for el in root.iter():
        tag = el.tag if isinstance(el.tag, str) else ""
        if _namespace(tag) not in {IXBRL, IXBRL_11}:
            continue
        local = _localname(tag)
        if local not in {"nonFraction", "nonNumeric"}:
            continue
        name = el.get("name")
        if not name:
            continue
        if local == "nonNumeric":
            continue
        yield name, el


def _parse_xml(path: Path) -> etree._Element:
    parser = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False, no_network=True)
    try:
        tree = etree.parse(str(path), parser=parser)
    except etree.XMLSyntaxError as exc:
        raise XbrlParseError(f"XML parse failed: {exc}") from exc
    root = tree.getroot()
    if root is None:
        raise XbrlParseError("empty XML document")
    return root


def parse_xbrl(path: str | Path, meta: DocumentMeta | None = None) -> ParsedDocument:
    p = Path(path)
    fmt = detect_format(p)
    if meta is None:
        meta = DocumentMeta(
            file=p.name,
            format=fmt,
            file_size_bytes=p.stat().st_size,
            sha256=sha256_file(p),
        )
    if fmt is DocumentFormat.UNKNOWN:
        raise XbrlParseError(f"not an XBRL/iXBRL document: {p.name}")

    root = _parse_xml(p)
    nsmap = _prefix_map(root)
    meta.xml_namespaces = dict(list(nsmap.items())[:40])
    contexts = _parse_contexts(root)
    units = _parse_units(root)

    is_inline = fmt is DocumentFormat.IXBRL
    facts: list[RawXbrlFact] = []
    iterator = _iter_inline_facts(root, nsmap) if is_inline else _iter_instance_facts(root, nsmap)

    for concept, el in iterator:
        ctx_ref = el.get("contextRef") or ""
        ctx = contexts.get(ctx_ref)
        if ctx is None:
            continue
        unit_ref = el.get("unitRef")
        unit = units.get(unit_ref or "")
        decimals_raw = el.get("decimals")
        decimals: int | None
        try:
            decimals = int(decimals_raw) if decimals_raw not in (None, "", "INF") else None
        except ValueError:
            decimals = None
        scale_raw = el.get("scale") if is_inline else None
        try:
            scale = int(scale_raw) if scale_raw else 0
        except ValueError:
            scale = 0
        is_nil = (el.get("nil") or "").lower() == "true"
        text = "".join(el.itertext()).strip() if not is_nil else ""
        value, status, raw_text = _parse_fact_text(text, scale, el.get("sign"), is_nil)
        facts.append(
            RawXbrlFact(
                concept=concept,
                namespace=_namespace(el.tag) if not is_inline else nsmap.get(concept.split(":")[0]),
                context_ref=ctx_ref,
                unit_ref=unit_ref,
                decimals=decimals,
                value_text=raw_text,
                value=value,
                status=status,
                period_type=ctx.period_type,
                period_start=ctx.start,
                period_end=ctx.end,
                dimensions=ctx.dimensions,
                entity=ctx.entity,
                is_inline=is_inline,
                scale=10**scale if scale else 1,
                sign=el.get("sign") == "-",
            )
        )

    parsed = ParsedDocument(meta=meta, xbrl_facts=facts, notes=[])
    parsed.xbrl_units = {
        uid: (f"{u.numerator}/{u.denominator}" if u.numerator and u.denominator else (u.measure or ""))
        for uid, u in units.items()
    }
    _apply_dei_metadata(parsed)
    return parsed


def _dei_fact(facts: list[RawXbrlFact], localname: str) -> RawXbrlFact | None:
    for f in facts:
        if f.concept.lower().endswith(localname.lower()):
            return f
    return None


def _apply_dei_metadata(parsed: ParsedDocument) -> None:
    """Fill document metadata from dei: facts when present."""
    meta = parsed.meta
    name = _dei_fact(parsed.xbrl_facts, ":EntityRegistrantName")
    if name and name.value_text:
        meta.company_name = name.value_text
        meta.company_name_source = "dei:EntityRegistrantName"
    period = _dei_fact(parsed.xbrl_facts, ":DocumentPeriodEndDate")
    if period and period.value_text:
        d = _parse_date(period.value_text)
        if d:
            meta.period_end = d
            meta.fiscal_year = d.year
            meta.fiscal_period = f"FY{d.year}"
    fy = _dei_fact(parsed.xbrl_facts, ":DocumentFiscalYearFocus")
    if fy and fy.value_text.isdigit():
        meta.fiscal_year = int(fy.value_text)
        meta.fiscal_period = f"FY{fy.value_text}"
    ticker = _dei_fact(parsed.xbrl_facts, ":TradingSymbol")
    if ticker and ticker.value_text:
        meta.ticker = ticker.value_text
    form = _dei_fact(parsed.xbrl_facts, ":DocumentType")
    if form and form.value_text:
        meta.form_type = form.value_text


# --------------------------------------------------------------------- classification
_BS_HINTS = ("assets", "liabilities", "stockholdersequity", "equity", "inventory", "receivable", "payable", "goodwill")
_IS_HINTS = ("revenue", "revenues", "sales", "costof", "grossprofit", "operatingincome", "netincomeloss",
             "profitloss", "earningspershare", "incometax", "researchanddevelopment", "sellinggeneral",
             "weightedaverage", "sharesoutstanding", "diluted")
_CF_HINTS = ("netcashprovidedbyused", "cashflowsfromused", "netcashexcludingexchange", "depreciation",
             "sharebasedcompensation", "paymentstoacquire", "proceedsfrom", "repaymentsof", "paymentsofdividends")


_CF_PREFIXES = (
    "netcashprovidedbyused",
    "increaseDecreaseIn".lower(),
    "payments",
    "proceedsfrom",
    "repaymentsof",
    "depreciation",
    "amortization",
    "sharebasedcompensation",
    "effectiveofexchangerate",
    "effectofexchangerate",
    "rightofuseassets",
)


def classify_xbrl_concept(
    concept: str,
    period_type: PeriodType | None = None,
) -> tuple[StatementType, float, str]:
    """Heuristic concept -> statement, using the concept name *and* its period kind.

    Instant + asset/liability/equity wording is a balance sheet; duration + flow
    wording is an income statement or cash flow. A duration fact whose name looks
    like a balance-sheet account is a supplemental disclosure, not a statement
    line, so it returns UNKNOWN instead of polluting the balance sheet.
    """
    local = concept.split(":")[-1].lower()
    if any(local.startswith(p) for p in _CF_PREFIXES) or any(h in local for h in _CF_HINTS):
        return StatementType.CASH_FLOW_STATEMENT, 0.9, "concept:cash-flow keyword"
    if any(h in local for h in _IS_HINTS):
        return StatementType.INCOME_STATEMENT, 0.9, "concept:income keyword"
    if any(h in local for h in _BS_HINTS):
        if period_type in (None, PeriodType.INSTANT):
            return StatementType.BALANCE_SHEET, 0.9, "concept:balance-sheet keyword (instant)"
        return StatementType.UNKNOWN, 0.0, "concept:balance-sheet wording on a duration fact"
    return StatementType.UNKNOWN, 0.0, "concept:no keyword"


__all__ = [
    "XBRLI",
    "XbrlContext",
    "XbrlParseError",
    "XbrlUnit",
    "classify_xbrl_concept",
    "detect_format",
    "parse_xbrl",
]
