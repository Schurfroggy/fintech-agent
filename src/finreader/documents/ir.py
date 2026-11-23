"""Intermediate representation shared by the parsers, extractor and validators.

These dataclasses are *not* part of the Reader -> Auditor contract; they are
internal, cheap and mutable during a run. Convert to ``finreader.models`` before
serialization.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..models import (
    ConsolidationScope,
    DocumentMeta,
    PeriodType,
    ReportPeriod,
    StatementType,
    ValueStatus,
)


@dataclass
class Word:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float


@dataclass
class TextLine:
    page: int
    line_index: int
    text: str
    words: list[Word] = field(default_factory=list)
    top: float = 0.0
    bottom: float = 0.0

    @property
    def x_center(self) -> float:
        if not self.words:
            return 0.0
        return (self.words[0].x0 + self.words[-1].x1) / 2


@dataclass
class PageDoc:
    number: int
    width: float
    height: float
    text: str
    lines: list[TextLine] = field(default_factory=list)
    tables: list["TableRegion"] = field(default_factory=list)
    is_scanned: bool = False


@dataclass
class TableRegion:
    table_id: str
    page: int
    bbox: tuple[float, float, float, float]
    rows: list[list[str]]
    method: str = "pdfplumber"
    caption: str | None = None
    header_lines: list[str] = field(default_factory=list)


@dataclass
class AmountCell:
    text: str
    value: Decimal | None
    status: ValueStatus
    x_center: float | None = None
    column_index: int | None = None
    bbox: tuple[float, float, float, float] | None = None
    note: str | None = None


@dataclass
class Row:
    row_index: int
    page: int
    label: str
    amounts: list[AmountCell]
    text: str
    bbox: tuple[float, float, float, float] | None = None
    line_index: int | None = None
    table_id: str | None = None
    is_subtotal: bool = False


@dataclass
class RawXbrlFact:
    concept: str
    namespace: str | None
    context_ref: str
    unit_ref: str | None
    decimals: int | None
    value_text: str
    value: Decimal | None
    period_type: PeriodType
    period_start: date | None
    period_end: date | None
    dimensions: dict[str, str] = field(default_factory=dict)
    entity: str | None = None
    is_inline: bool = False
    page: int | None = None
    scale: int = 1
    sign: bool = False
    status: ValueStatus = ValueStatus.PRESENT


@dataclass
class StatementBlock:
    """A located statement region plus its resolved header metadata."""

    statement: StatementType
    title: str
    page_start: int
    page_end: int
    rows: list[Row] = field(default_factory=list)
    periods: list[ReportPeriod] = field(default_factory=list)
    currency: str | None = None
    scale: int = 1
    scope: ConsolidationScope = ConsolidationScope.UNKNOWN
    unit_label: str | None = None
    confidence: float = 1.0
    method: str = "heuristic"
    table_ids: list[str] = field(default_factory=list)
    header_lines: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class ParsedDocument:
    meta: DocumentMeta
    pages: list[PageDoc] = field(default_factory=list)
    xbrl_facts: list[RawXbrlFact] = field(default_factory=list)
    xbrl_units: dict[str, str] = field(default_factory=dict, repr=False)
    scale_hint: int | None = None
    currency_hint: str | None = None
    notes: list[str] = field(default_factory=list)

    def page(self, number: int) -> PageDoc | None:
        for p in self.pages:
            if p.number == number:
                return p
        return None

    @property
    def full_text(self) -> str:
        return "\n".join(p.text for p in self.pages)


__all__ = [
    "AmountCell",
    "PageDoc",
    "ParsedDocument",
    "RawXbrlFact",
    "Row",
    "StatementBlock",
    "TableRegion",
    "TextLine",
    "Word",
    "ConsolidationScope",
    "PeriodType",
    "ReportPeriod",
    "StatementType",
    "ValueStatus",
]
