"""Issues and human-review items produced by the Reader."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import ConfigDict, Field

from .core import StrictModel, SourceLocation
from .enums import (
    IssueCategory,
    IssueStatus,
    ResolutionAction,
    ReviewReason,
    Severity,
    StatementType,
)


class ExtractionIssue(StrictModel):
    """A recorded problem. Reader issues are about *reading quality*, not correctness
    of the accounting treatment (that is the Auditor's job)."""

    issue_id: str
    stage: str = Field(description="Pipeline stage that raised it: parse|classify|extract|map|validate.")
    severity: Severity
    category: IssueCategory
    code: str = Field(description="Stable machine-readable code, e.g. 'PERIOD_MISMATCH'.")
    message: str
    statement: StatementType | None = None
    fact_id: str | None = None
    evidence_id: str | None = None
    location: SourceLocation | None = None
    resolution_action: ResolutionAction = ResolutionAction.NONE
    status: IssueStatus = IssueStatus.OPEN
    attempt: int = Field(default=0, ge=0, description="Retry attempt number (0 = first try).")
    details: dict[str, object] = Field(default_factory=dict)


class ReviewItem(StrictModel):
    """One item in the human review queue, consumable by a UI or by the CLI."""

    review_id: str
    reason: ReviewReason
    question: str = Field(description="Self-contained question for the reviewer.")
    statement: StatementType | None = None
    fact_id: str | None = None
    issue_ids: list[str] = Field(default_factory=list)
    candidates: list[str] = Field(
        default_factory=list, description="Suggested canonical names / values, best first."
    )
    context: dict[str, object] = Field(default_factory=dict)
    status: Literal["open", "resolved", "skipped"] = "open"
    resolution: str | None = None
    resolved_by: str | None = None
    resolved_at: datetime | None = None


class NodeLog(StrictModel):
    """Structured execution log for one graph node (observability requirement)."""

    node: str
    started_at: datetime
    duration_ms: float = Field(ge=0.0)
    status: Literal["ok", "retried", "skipped", "failed", "interrupted"]
    message: str | None = None
    counters: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    error: str | None = None


class LLMUsage(StrictModel):
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    model: str | None = None
    provider: str | None = None

    def merge(self, other: "LLMUsage") -> "LLMUsage":
        return LLMUsage(
            calls=self.calls + other.calls,
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            estimated_cost_usd=round(self.estimated_cost_usd + other.estimated_cost_usd, 6),
            model=other.model or self.model,
            provider=other.provider or self.provider,
        )


class ReaderMetrics(StrictModel):
    statements_found: int = 0
    statements_expected: int = 3
    facts_total: int = 0
    facts_present: int = 0
    facts_missing: int = 0
    facts_not_applicable: int = 0
    facts_unmapped: int = 0
    facts_review_required: int = 0
    duplicate_facts: int = 0
    source_conflicts: int = 0
    issues_error: int = 0
    issues_warning: int = 0
    coverage: dict[str, float] = Field(
        default_factory=dict, description="statement -> fraction of required concepts found."
    )
    total_duration_ms: float = 0.0
    stage_durations_ms: dict[str, float] = Field(default_factory=dict)


class AgentStep(StrictModel):
    """One decision of the control loop: what was chosen, why, and what happened."""

    step: int = Field(ge=1)
    action: str = Field(description="Tool the agent invoked, e.g. 'content_classify'.")
    rationale: str = Field(description="Which goal deficits motivated this action.")
    observation: str = Field(default="", description="What the action returned / changed.")
    ok: bool = True
    started_at: datetime
    duration_ms: float = Field(ge=0.0)


class PipelineInfo(StrictModel):
    name: str = "finreader.langgraph"
    version: str = "0.1.0"
    graph_id: str | None = None
    checkpointer: str = Field(default="memory", description="memory | sqlite | none")
    nodes: list[NodeLog] = Field(default_factory=list)
    retries: dict[str, int] = Field(default_factory=dict)
    agent_trace: list[AgentStep] = Field(
        default_factory=list,
        description="Control-loop decisions. Empty means the deterministic fast path already met the goal.",
    )
    goal: str | None = Field(default=None, description="Success criteria the loop is optimizing.")


class ReaderConfigSnapshot(StrictModel):
    model_config = ConfigDict(extra="allow")

    use_llm: bool = False
    llm_model: str | None = None
    llm_temperature: float | None = None
    max_retries: int = 2
    fuzzy_threshold: float = 0.86
    min_mapping_confidence: float = 0.75
    review_mode: str = "auto"
