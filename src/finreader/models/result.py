"""Top-level ReaderResult: the single JSON document the Auditor consumes."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .core import SCHEMA_VERSION, FinancialReport, StrictModel
from .enums import RunStatus
from .issues import (
    ExtractionIssue,
    LLMUsage,
    PipelineInfo,
    ReaderConfigSnapshot,
    ReaderMetrics,
    ReviewItem,
)


class AuditorHints(StrictModel):
    """Non-authoritative hints. The Auditor must not treat these as conclusions."""

    periods_available: list[str] = Field(default_factory=list)
    statements_available: list[str] = Field(default_factory=list)
    partially_read: bool = Field(
        default=False, description="True when any statement is missing or materially incomplete."
    )
    recommended_focus: list[str] = Field(
        default_factory=list, description="Areas where the reader is least confident."
    )


class ReaderResult(StrictModel):
    schema_version: Literal["reader.v1.0"] = SCHEMA_VERSION  # type: ignore[assignment]
    run_id: str
    generated_at: datetime
    status: RunStatus
    report: FinancialReport
    issues: list[ExtractionIssue] = Field(default_factory=list)
    review_queue: list[ReviewItem] = Field(default_factory=list)
    metrics: ReaderMetrics = Field(default_factory=ReaderMetrics)
    llm_usage: LLMUsage = Field(default_factory=LLMUsage)
    pipeline: PipelineInfo = Field(default_factory=PipelineInfo)
    config: ReaderConfigSnapshot = Field(default_factory=ReaderConfigSnapshot)
    auditor_hints: AuditorHints = Field(default_factory=AuditorHints)
    error: str | None = Field(default=None, description="Fatal error message, if status=failed.")

    def to_json(self, indent: int = 2) -> str:
        return self.model_dump_json(indent=indent)

    def open_review_items(self) -> list[ReviewItem]:
        return [r for r in self.review_queue if r.status == "open"]

    def blocking_issues(self) -> list[ExtractionIssue]:
        return [i for i in self.issues if i.severity.value == "error"]
