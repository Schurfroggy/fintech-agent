"""Core Reader domain models: evidence, facts, statements, report.

Design rules enforced here (they are the Reader's ethical contract):

1. Every fact carries at least one ``Evidence`` with a resolvable location.
2. ``value`` is a Decimal serialized as a JSON *string* -> no float drift.
3. ``value_status`` separates a reported 0 / missing / not-applicable.
4. Raw text is always preserved next to the normalized number, so any consumer
   can re-derive the number and detect a bad conversion.
5. Nothing in this module makes an accounting judgement. It only records what
   the document says, where it says it, and how confident the reader is.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, field_validator, model_validator

from .enums import (
    ConsolidationScope,
    DocumentFormat,
    ExtractionMethod,
    MappingMethod,
    PeriodType,
    StatementType,
    ValueStatus,
)

SCHEMA_VERSION = "reader.v1.0"

#: Decimal that is emitted as a JSON string (never as a float).
DecimalStr = Annotated[
    Decimal,
    WithJsonSchema(
        {
            "type": "string",
            "pattern": r"^-?(0|[1-9]\d*)(\.\d+)?$",
            "examples": ["150000000.00"],
            "description": "Arbitrary-precision decimal encoded as a string.",
        }
    ),
]

#: 0..1 confidence, kept as float on purpose (it is a heuristic, not money).
Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=False)


class SourceLocation(StrictModel):
    """Where a value physically lives in the source document."""

    file: str = Field(description="File name as provided to the Reader (not an absolute path).")
    page: int | None = Field(default=None, ge=1, description="1-based PDF page number.")
    page_end: int | None = Field(default=None, ge=1)
    bbox: tuple[float, float, float, float] | None = Field(
        default=None, description="(x0, y0, x1, y1) in PDF points, top-left origin."
    )
    table_id: str | None = Field(default=None, description="Stable id of the extracted table.")
    row_index: int | None = Field(default=None, ge=0, description="0-based row inside the table.")
    column_index: int | None = Field(default=None, ge=0)
    line_index: int | None = Field(default=None, ge=0, description="0-based text row on the page.")
    section_heading: str | None = Field(default=None, description="Nearest heading above the row.")
    char_range: tuple[int, int] | None = Field(
        default=None, description="Character offsets in the page text, [start, end)."
    )


class XbrlFactDetail(StrictModel):
    """Raw XBRL metadata, preserved verbatim for traceability."""

    concept: str = Field(description="Prefixed QName, e.g. 'us-gaap:Assets'.")
    namespace_uri: str | None = None
    context_ref: str | None = None
    unit_ref: str | None = None
    decimals: int | None = Field(default=None, description="XBRL 'decimals' attribute (precision, not scale).")
    value_text: str = Field(description="The literal text of the fact.")
    entity_identifier: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    dimensions: dict[str, str] = Field(
        default_factory=dict, description="Dimension QName -> member QName."
    )
    is_inline: bool = Field(default=False, description="True for iXBRL ix:nonFraction facts.")
    source_document: str | None = None


class Evidence(StrictModel):
    evidence_id: str
    location: SourceLocation
    original_text: str = Field(description="Verbatim text/cells the value was read from.")
    parser: str = Field(description="Parser that produced it, e.g. 'pdfplumber.table@0.11'.")
    extraction_method: ExtractionMethod
    xbrl: XbrlFactDetail | None = None
    notes: str | None = None


class DocumentMeta(StrictModel):
    """Node 1 (Document Loader) output."""

    file: str
    format: DocumentFormat
    file_size_bytes: int = Field(ge=0)
    sha256: str = Field(min_length=64, max_length=64)
    page_count: int | None = Field(default=None, ge=0)
    company_name: str | None = None
    company_name_source: str | None = Field(
        default=None, description="How the name was obtained: 'dei:EntityRegistrantName', 'regex', ..."
    )
    ticker: str | None = None
    period_end: date | None = None
    fiscal_year: int | None = None
    fiscal_period: str | None = Field(default=None, description="e.g. 'FY2025', 'Q3-2025'.")
    currency_hint: str | None = Field(default=None, description="Detected but unverified currency.")
    scale_hint: int | None = Field(
        default=None, description="Detected statement multiplier, e.g. 1000 for 'in thousands'."
    )
    is_scanned: bool | None = Field(
        default=None, description="True when page text density indicates an image-only PDF."
    )
    is_encrypted: bool = False
    language: str | None = None
    title: str | None = None
    form_type: str | None = Field(default=None, description="e.g. '10-K', detected from text.")
    xml_namespaces: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)

    @field_validator("sha256")
    @classmethod
    def _lower_hex(cls, v: str) -> str:
        v = v.lower()
        if any(c not in "0123456789abcdef" for c in v):
            raise ValueError("sha256 must be hex")
        return v


class ReportPeriod(StrictModel):
    period_type: PeriodType
    period_start: date | None = None
    period_end: date
    fiscal_year: int | None = None
    label: str = Field(description="Human label as printed/derived, e.g. '2025-12-31' or 'FY2025'.")
    is_primary: bool = Field(
        default=False, description="The current period (vs. a comparative period)."
    )

    @model_validator(mode="after")
    def _check(self) -> "ReportPeriod":
        if self.period_type is PeriodType.DURATION and self.period_start is None:
            raise ValueError("duration period requires period_start")
        if self.period_start and self.period_start > self.period_end:
            raise ValueError("period_start must be <= period_end")
        return self


class FinancialFact(StrictModel):
    """One normalized line item with full provenance. The Reader's atomic unit."""

    fact_id: str
    statement: StatementType
    canonical_name: str | None = Field(
        default=None,
        description="Canonical concept id, e.g. 'total_assets'. NULL when unmapped (never guessed).",
    )
    original_name: str = Field(description="Line label exactly as printed.")
    value: DecimalStr | None = Field(
        default=None,
        description="Value in base units of `unit` (scale already applied). NULL iff not present.",
    )
    raw_value_text: str = Field(description="Amount exactly as printed, e.g. '(1,234)'.")
    value_status: ValueStatus = ValueStatus.PRESENT
    currency: str | None = Field(default=None, description="ISO-4217-ish code, e.g. 'USD'.")
    unit: str = Field(default="currency", description="'currency' | 'shares' | 'per_share' | 'pure'.")
    scale: int = Field(default=1, description="Multiplier applied to get `value` (1, 1000, 1e6).")
    raw_value: DecimalStr | None = Field(
        default=None, description="Value as printed, before `scale` (kept for re-derivation)."
    )
    period_type: PeriodType
    period_start: date | None = None
    period_end: date
    fiscal_year: int | None = None
    period_label: str | None = None
    is_comparative: bool = Field(
        default=False, description="True for prior-period comparison columns."
    )
    consolidation_scope: ConsolidationScope = ConsolidationScope.UNKNOWN
    dimensions: dict[str, str] = Field(default_factory=dict)
    source: SourceLocation
    evidence: list[Evidence] = Field(min_length=1)
    extraction_method: ExtractionMethod
    mapping_method: MappingMethod = MappingMethod.UNMAPPED
    mapping_confidence: Confidence = 1.0
    confidence: Confidence = Field(default=1.0, description="Confidence that value+period+label are right.")
    review_required: bool = False
    review_reasons: list[str] = Field(default_factory=list)
    notes: str | None = None

    @model_validator(mode="after")
    def _invariants(self) -> "FinancialFact":
        if self.value_status is ValueStatus.PRESENT:
            if self.value is None:
                raise ValueError("value_status=present requires a value")
        elif self.value is not None:
            raise ValueError("value must be null unless value_status=present")
        if self.canonical_name is None and self.mapping_method is not MappingMethod.UNMAPPED:
            raise ValueError("mapping_method must be 'unmapped' when canonical_name is null")
        return self

    def dedupe_key(self) -> tuple[Any, ...]:
        """Identity used to detect duplicate facts across tables / parsers."""
        return (
            self.canonical_name or self.original_name.lower().strip(),
            self.period_end,
            self.period_start,
            self.period_type.value,
            self.consolidation_scope.value,
            self.currency,
            self.statement.value,
        )


class FinancialStatement(StrictModel):
    statement: StatementType
    title: str = Field(description="Section title as printed, e.g. 'CONSOLIDATED BALANCE SHEETS'.")
    scope: ConsolidationScope = ConsolidationScope.UNKNOWN
    currency: str | None = None
    unit_label: str | None = Field(default=None, description="e.g. 'in millions, except per share data'.")
    scale: int = 1
    periods: list[ReportPeriod] = Field(default_factory=list)
    page_numbers: list[int] = Field(default_factory=list)
    table_ids: list[str] = Field(default_factory=list)
    facts: list[FinancialFact] = Field(default_factory=list)
    is_present: bool = True
    classification_method: str = "heuristic"
    classification_confidence: Confidence = 1.0


class FinancialReport(StrictModel):
    """The normalized report. One document may yield one FinancialReport."""

    report_id: str
    document: DocumentMeta
    company_name: str | None = None
    fiscal_year: int | None = None
    periods: list[ReportPeriod] = Field(default_factory=list)
    statements: list[FinancialStatement] = Field(default_factory=list)
    xbrl_taxonomy: str | None = Field(default=None, description="e.g. 'us-gaap' / 'ifrs-full'.")
    reader_version: str = "0.1.0"

    def statement(self, kind: StatementType) -> FinancialStatement | None:
        for s in self.statements:
            if s.statement == kind:
                return s
        return None

    @property
    def all_facts(self) -> list[FinancialFact]:
        return [f for s in self.statements for f in s.facts]


def sha256_of_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def utcnow() -> datetime:
    return datetime.now().astimezone()
