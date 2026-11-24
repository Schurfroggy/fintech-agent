"""Graph state and run options — deliberately small.

FinReporting owns extraction, so the graph is: load -> validate -> export.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import ConfigDict, Field

from ..audit.models import AuditOutcome
from ..concepts import Taxonomy
from ..config import Settings
from ..filing_source import PdfSource, SecHtmlSource
from ..models import DocumentMeta, ExtractionIssue, FinancialFact, NodeLog, ReaderResult, RunStatus, StrictModel


class RunOptions(StrictModel):
    model_config = ConfigDict(extra="forbid")

    market: Literal["us", "cn", "jp"] = "us"
    symbol: str | None = None
    cik: str | None = None
    pdf: str | None = None
    xbrl_zip: str | None = None
    output_path: str | None = None


@dataclass(frozen=True)
class GraphDeps:
    settings: Settings
    taxonomy: Taxonomy


class ReaderState(TypedDict, total=False):
    run_id: str
    options: RunOptions
    document: DocumentMeta | None
    facts: list[FinancialFact]
    issues: list[ExtractionIssue]
    coverage: dict[str, float]
    stats: dict[str, int]
    stage: str
    status: RunStatus
    error: str | None
    logs: list[NodeLog]
    durations: dict[str, float]
    result: ReaderResult | None
    pdf_source: PdfSource | None
    sec_source: SecHtmlSource
    audit: AuditOutcome


class NodeUpdate(TypedDict, total=False):
    document: DocumentMeta | None
    facts: list[FinancialFact]
    issues: list[ExtractionIssue]
    coverage: dict[str, float]
    stats: dict[str, int]
    stage: str
    status: RunStatus
    error: str | None
    logs: list[NodeLog]
    durations: dict[str, float]
    result: ReaderResult | None
    pdf_source: PdfSource | None


__all__ = ["GraphDeps", "NodeUpdate", "ReaderState", "RunOptions"]
