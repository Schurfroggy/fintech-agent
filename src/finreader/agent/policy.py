"""Goal model + action selection for the control loop.

This is the part that makes the system an agent rather than a pipeline:

* a explicit **goal** (``GOAL``) with measurable success criteria;
* a **deficit report** computed from the current state;
* a **policy** that picks the next tool to close the biggest deficit;
* it remembers what it already tried, so it cannot loop forever.

The policy is deterministic by default so runs stay reproducible. An LLM can be
plugged in to choose among the *same* tools, but never to invent values.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from ..models import ExtractionIssue, FinancialFact, IssueCategory, Severity, StatementType, ValueStatus
from ..documents.ir import StatementBlock

GOAL = (
    "all three primary statements located; per-statement coverage >= threshold; "
    "unmapped share <= 15%; no ambiguous amounts; conflicts escalated to a human"
)

REQUIRED = (StatementType.BALANCE_SHEET, StatementType.INCOME_STATEMENT, StatementType.CASH_FLOW_STATEMENT)

#: Tools the loop may choose. ``content_classify`` and friends are all read-only:
#: they add facts or improve them, they never overwrite a reported number.
ACTIONS = (
    "content_classify",  # locate a statement by its content when its heading is missing
    "alt_parse",  # re-parse with table-detection / looser line grouping
    "relax_mapping",  # retry only the unmapped labels with a lower fuzzy threshold
    "llm_map",  # adjudicate the unmapped labels against the closed taxonomy
    "escalate",  # stop and hand the residual problems to a human
)


@dataclass(frozen=True)
class Deficit:
    kind: str
    severity: float
    detail: str


@dataclass
class GoalReport:
    met: bool
    deficits: list[Deficit] = field(default_factory=list)
    summary: str = ""

    def kinds(self) -> set[str]:
        return {d.kind for d in self.deficits}


def assess(
    blocks: list[StatementBlock],
    facts: list[FinancialFact],
    issues: list[ExtractionIssue],
    history: list[str],
    *,
    min_coverage: float = 0.6,
    max_unmapped_share: float = 0.15,
) -> GoalReport:
    deficits: list[Deficit] = []
    found = {b.statement for b in blocks if b.rows or b.periods}

    missing = [s for s in REQUIRED if s not in found]
    if missing:
        deficits.append(
            Deficit(
                "missing_statement",
                1.0,
                "missing: " + ", ".join(s.value for s in missing),
            )
        )

    per_statement: dict[StatementType, list[FinancialFact]] = {s: [] for s in REQUIRED}
    for f in facts:
        per_statement.setdefault(f.statement, []).append(f)

    low = [
        f"{s.value}={len(v)} facts"
        for s, v in per_statement.items()
        if s in found and len(v) < 5
    ]
    if low:
        deficits.append(Deficit("thin_statement", 0.6, "; ".join(low)))

    ambiguous = [f for f in facts if f.value_status is ValueStatus.AMBIGUOUS]
    if ambiguous:
        deficits.append(Deficit("ambiguous_amounts", 0.8, f"{len(ambiguous)} unparsable amounts"))

    conflicts = [i for i in issues if i.category is IssueCategory.SOURCE_CONFLICT]
    if conflicts:
        deficits.append(Deficit("conflict", 0.9, f"{len(conflicts)} conflicting values need a human"))

    unmapped = [f for f in facts if f.canonical_name is None]
    if facts and len(unmapped) / len(facts) > max_unmapped_share:
        share = len(unmapped) / len(facts)
        deficits.append(
            Deficit(
                "unmapped",
                0.5 + min(share, 0.5),
                f"{len(unmapped)}/{len(facts)} ({share:.0%}) unmapped",
            )
        )

    errors = [i for i in issues if i.severity is Severity.ERROR and i.category is not IssueCategory.SOURCE_CONFLICT]
    if errors:
        deficits.append(Deficit("errors", 0.9, f"{len(errors)} error-severity issues"))

    deficits.sort(key=lambda d: -d.severity)
    blocking = {"missing_statement", "thin_statement", "conflict", "ambiguous_amounts", "errors"}
    met = not any(d.kind in blocking for d in deficits)
    if facts and len(unmapped) / len(facts) > 0.5:
        met = False
    summary = "goal met" if met else "; ".join(f"{d.kind} ({d.detail})" for d in deficits)
    return GoalReport(met=met, deficits=deficits, summary=summary)


def choose_action(report: GoalReport, tried: set[str], *, llm_enabled: bool) -> str | None:
    """Deterministic policy: close the most severe unaddressed deficit."""
    for deficit in report.deficits:
        for action in _candidates(deficit.kind, llm_enabled):
            if action not in tried:
                return action
    return None


def _candidates(kind: str, llm_enabled: bool) -> list[str]:
    if kind == "missing_statement":
        return ["content_classify", "alt_parse", "escalate"]
    if kind == "thin_statement":
        return ["alt_parse", "content_classify", "escalate"]
    if kind == "ambiguous_amounts":
        return ["alt_parse", "escalate"]
    if kind == "conflict":
        return ["escalate"]
    if kind == "unmapped":
        return (["llm_map"] if llm_enabled else []) + ["relax_mapping", "escalate"]
    if kind == "errors":
        return ["alt_parse", "escalate"]
    return []


__all__ = ["ACTIONS", "GOAL", "Deficit", "GoalReport", "REQUIRED", "assess", "choose_action"]
