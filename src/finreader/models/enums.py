"""Enumerations shared by the Reader output schema and the internal pipeline.

These enums are part of the public Reader -> Auditor contract: values are stable
strings, and the JSON schema in ``schemas/reader_output.schema.json`` is generated
from them. Never rename a member without bumping ``SCHEMA_VERSION``.
"""

from __future__ import annotations

from enum import Enum


class StrEnum(str, Enum):
    """str-backed enum with a stable ``.value`` used in JSON."""

    def __str__(self) -> str:  # pragma: no cover - convenience only
        return self.value


class StatementType(StrEnum):
    BALANCE_SHEET = "balance_sheet"
    INCOME_STATEMENT = "income_statement"
    CASH_FLOW_STATEMENT = "cash_flow_statement"
    UNKNOWN = "unknown"


class PeriodType(StrEnum):
    INSTANT = "instant"  # 时点值: balance sheet
    DURATION = "duration"  # 期间值: income statement, cash flow


class ConsolidationScope(StrEnum):
    CONSOLIDATED = "consolidated"
    PARENT_ONLY = "parent_only"
    UNKNOWN = "unknown"


class ValueStatus(StrEnum):
    """Distinguishes a reported 0 from a missing value and from "not applicable".

    * PRESENT        -> the statement reports a number (including 0)
    * MISSING        -> the line item exists but the amount is blank / unreadable
    * NOT_APPLICABLE -> the statement explicitly prints a dash or "N/A"
    * AMBIGUOUS      -> the cell could not be interpreted confidently
    """

    PRESENT = "present"
    MISSING = "missing"
    NOT_APPLICABLE = "not_applicable"
    AMBIGUOUS = "ambiguous"


class ExtractionMethod(StrEnum):
    XBRL_FACT = "xbrl_fact"
    IXBRL_FACT = "ixbrl_fact"
    PDF_TABLE = "pdf_table"
    PDF_TEXT_ROW = "pdf_text_row"
    OCR = "ocr"
    MANUAL = "manual"


class MappingMethod(StrEnum):
    XBRL_CONCEPT = "xbrl_concept"  # direct hit on a standard taxonomy concept
    EXACT_LABEL = "exact_label"  # exact (normalized) label match against synonyms
    SYNONYM = "synonym"  # curated synonym / rule hit
    FUZZY = "fuzzy"  # similarity score above threshold
    LLM = "llm"  # LLM adjudication with evidence grounding
    MANUAL = "manual"
    UNMAPPED = "unmapped"


class DocumentFormat(StrEnum):
    PDF = "pdf"
    XBRL_INSTANCE = "xbrl_instance"  # .xml / .xbrl
    IXBRL = "ixbrl"  # inline XBRL embedded in HTML
    FINREPORTING = "finreporting"  # extracted by the vendored FinReporting US module
    UNKNOWN = "unknown"


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class IssueCategory(StrEnum):
    UNSUPPORTED_DOCUMENT = "unsupported_document"
    ENCRYPTED_DOCUMENT = "encrypted_document"
    OCR_REQUIRED = "ocr_required"
    PARSE_ERROR = "parse_error"
    TABLE_NOT_FOUND = "table_not_found"
    STATEMENT_MISSING = "statement_missing"
    STATEMENT_AMBIGUOUS = "statement_ambiguous"
    EXTRACTION_ERROR = "extraction_error"
    NUMERIC_CONVERSION = "numeric_conversion"
    UNIT_INCONSISTENT = "unit_inconsistent"
    CURRENCY_INCONSISTENT = "currency_inconsistent"
    PERIOD_INCONSISTENT = "period_inconsistent"
    PERIOD_MISALIGNED = "period_misaligned"
    DUPLICATE_FACT = "duplicate_fact"
    SOURCE_CONFLICT = "source_conflict"
    MISSING_EVIDENCE = "missing_evidence"
    SCALE_AMBIGUITY = "scale_ambiguity"
    MAPPING_UNRESOLVED = "mapping_unresolved"
    MAPPING_LOW_CONFIDENCE = "mapping_low_confidence"
    COVERAGE_LOW = "coverage_low"
    SCHEMA_VIOLATION = "schema_violation"
    UPSTREAM_ANOMALY = "upstream_anomaly"
    XBRL_CONTEXT_ERROR = "xbrl_context_error"
    XBRL_UNIT_ERROR = "xbrl_unit_error"


class IssueStatus(StrEnum):
    OPEN = "open"
    RETRIED = "retried"
    RESOLVED = "resolved"
    AWAITING_REVIEW = "awaiting_review"
    WAIVED = "waived"


class ResolutionAction(StrEnum):
    """What the graph should do about an issue. Consumed by conditional edges."""

    NONE = "none"
    RETRY_PARSE = "retry_parse"
    RETRY_EXTRACT = "retry_extract"
    RETRY_MAPPING = "retry_mapping"
    MANUAL_REVIEW = "manual_review"
    ABORT = "abort"


class ReviewReason(StrEnum):
    UNMAPPED_CONCEPT = "unmapped_concept"
    LOW_CONFIDENCE_MAPPING = "low_confidence_mapping"
    SOURCE_CONFLICT = "source_conflict"
    UNIT_AMBIGUITY = "unit_ambiguity"
    PERIOD_AMBIGUITY = "period_ambiguity"
    NUMERIC_PARSE = "numeric_parse"
    MISSING_STATEMENT = "missing_statement"
    LOW_COVERAGE = "low_coverage"
    OCR_REQUIRED = "ocr_required"
    OTHER = "other"


class RunStatus(StrEnum):
    SUCCESS = "success"  # all three statements found, no blocking issues
    PARTIAL = "partial"  # usable output, but gaps / unresolved items
    AWAITING_REVIEW = "awaiting_review"  # paused for a human decision
    FAILED = "failed"


class Stage(StrEnum):
    INIT = "init"
    LOAD = "load"
    PARSE = "parse"
    CLASSIFY = "classify"
    EXTRACT = "extract"
    MAP = "map"
    VALIDATE = "validate"
    REVIEW = "review"
    EXPORT = "export"
    DONE = "done"
    FAILED = "failed"
