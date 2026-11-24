"""Data shared by the filing index, planner, checks and report renderer."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..models import XbrlFactDetail


@dataclass(frozen=True)
class AuditOutcome:
    status: Literal["completed", "partial", "failed", "skipped"]
    message: str
    reader_path: Path | None = None
    report_path: Path | None = None


@dataclass(frozen=True)
class Evidence:
    id: str
    page: int
    line: int
    text: str
    section: str = ""
    column: str = ""
    header_page: int | None = None
    unit_label: str = ""
    unit_page: int | None = None
    anchor: str | None = None


@dataclass(frozen=True)
class Cell:
    evidence: Evidence
    statement: str
    scope: str
    label: str
    year: int
    period_end: str | None
    printed: Decimal
    scale: int
    currency: str | None
    unit: str
    period_start: str | None = None
    raw_text: str | None = None
    xbrl: XbrlFactDetail | None = None

    @property
    def value(self) -> Decimal:
        return self.printed * self.scale

    @property
    def resolution(self) -> Decimal:
        return Decimal(1).scaleb(self.printed.as_tuple().exponent) * self.scale


@dataclass(frozen=True)
class Claim:
    id: str
    kind: Literal["amount", "growth", "narrative"]
    fact_id: str | None = None
    value: Decimal | None = None
    text: str = ""
    query: str = ""


@dataclass(frozen=True)
class Finding:
    status: Literal["verified", "difference", "review"]
    reason: str
    evidence: tuple[Evidence, ...] = ()
    original: Decimal | None = None
    disclosed: Decimal | None = None
    difference: Decimal | None = None


class NarrativeDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=180)
    query: str = Field(min_length=1, max_length=64)


class DraftPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amounts: list[str] = Field(min_length=1, max_length=15)
    growth: list[str] = Field(default_factory=list, max_length=3)
    narratives: list[NarrativeDraft] = Field(default_factory=list, max_length=3)


class NarrativeReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_id: str
    status: Literal["verified", "difference", "review"]
    evidence_ids: list[str] = Field(default_factory=list, max_length=4)
    reason: str = Field(min_length=1, max_length=240)
