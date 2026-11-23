"""Explicit LangGraph state + per-node contracts.

Every node receives ``ReaderState`` and returns a *partial* update (LangGraph
merges it). Payloads are Pydantic models / plain dataclasses so a checkpointer
can serialize them; nothing here is a side channel.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import Field

from ..config import Settings
from ..documents.ir import ParsedDocument, StatementBlock
from ..mapping import CanonicalMapper, Taxonomy
from ..models import (
    AgentStep,
    DocumentMeta,
    ExtractionIssue,
    FinancialFact,
    LLMUsage,
    NodeLog,
    ReaderResult,
    ReviewItem,
    RunStatus,
    Stage,
    StrictModel,
)
from ..llm.client import LLMClientProtocol


class RunOptions(StrictModel):
    """Per-run knobs (kept separate from process-wide ``Settings``)."""

    use_llm: bool = False
    max_retries: int = Field(default=2, ge=0, le=5)
    review_mode: Literal["auto", "interactive", "skip"] = "auto"
    max_pages: int | None = Field(default=None, ge=1)
    output_path: str | None = None
    strict: bool = Field(default=False, description="Treat warnings as blocking for status=success")
    engine: Literal["native", "finreporting"] = Field(
        default="native", description="native = our PDF/XBRL pipeline; finreporting = vendored US extractor"
    )
    symbol: str | None = None
    cik: str | None = None


@dataclass(frozen=True)
class GraphDeps:
    """Everything a node may depend on; injected once, so nodes stay testable."""

    settings: Settings
    taxonomy: Taxonomy
    mapper: CanonicalMapper
    llm: LLMClientProtocol


class ReaderState(TypedDict, total=False):
    # --- inputs
    run_id: str
    input_path: str
    options: RunOptions
    # --- document
    document: DocumentMeta | None
    parsed: ParsedDocument | None
    blocks: list[StatementBlock]
    # --- extraction
    facts: list[FinancialFact]
    issues: list[ExtractionIssue]
    review_items: list[ReviewItem]
    coverage: dict[str, float]
    stats: dict[str, int]
    # --- control
    attempts: dict[str, int]
    stage: str
    status: RunStatus
    route: str
    agent_trace: list[AgentStep]
    error: str | None
    # --- control loop
    agent_trace: list[AgentStep]
    # --- observability
    logs: list[NodeLog]
    llm_usage: LLMUsage
    durations: dict[str, float]
    # --- output
    result: ReaderResult | None


class NodeUpdate(TypedDict, total=False):
    """What a node function returns (a partial ReaderState)."""

    document: DocumentMeta | None
    parsed: ParsedDocument | None
    blocks: list[StatementBlock]
    facts: list[FinancialFact]
    issues: list[ExtractionIssue]
    review_items: list[ReviewItem]
    coverage: dict[str, float]
    stats: dict[str, int]
    attempts: dict[str, int]
    stage: str
    status: RunStatus
    route: str
    agent_trace: list[AgentStep]
    error: str | None
    logs: list[NodeLog]
    llm_usage: LLMUsage
    durations: dict[str, float]
    result: ReaderResult | None


__all__ = ["GraphDeps", "NodeUpdate", "ReaderState", "RunOptions", "Stage"]
