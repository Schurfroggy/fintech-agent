"""Deterministic canonical mapping engine.

Chain (first hit wins, every step recorded):

1. ``xbrl``     — the reported XBRL concept is in the canonical taxonomy.
2. ``rule``     — a curated token rule matches (highest priority first).
3. ``exact``    — the normalized label equals a curated synonym.
4. ``fuzzy``    — similarity >= threshold *and* a clear margin over runner-up.
5. ``llm``      — only if enabled and steps 1-4 failed; LLM picks from a closed
                  candidate list or answers ``null`` (never free text).
6. ``unmapped`` — no canonical name. The fact goes to review. Never guessed.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable, Sequence

import yaml

from ..models import MappingMethod, StatementType
from .taxonomy import Concept, Taxonomy, data_dir, load_taxonomy, normalize_label


def _tok(text: str) -> str:
    return _singular_token(normalize_label(text))


def _singular_token(key: str) -> str:
    tokens = []
    for t in key.split():
        if len(t) > 3 and t.endswith("ies"):
            t = t[:-3] + "y"
        elif len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        tokens.append(t)
    return " ".join(tokens)


def tokens_of(text: str) -> frozenset[str]:
    return frozenset(_singular_token(normalize_label(text)).split())


@dataclass(frozen=True)
class LabelRule:
    id: str
    statement: StatementType
    all_of: frozenset[str]
    any_of: frozenset[str]
    none_of: frozenset[str]
    concept: str
    priority: int


@dataclass
class MappingDecision:
    canonical_name: str | None
    method: MappingMethod
    confidence: float
    score: float = 0.0
    candidates: list[tuple[str, float]] = field(default_factory=list)
    rationale: str = ""
    concept: Concept | None = None

    @property
    def is_mapped(self) -> bool:
        return self.canonical_name is not None


class CanonicalMapper:
    def __init__(
        self,
        taxonomy: Taxonomy | None = None,
        rules: Sequence[LabelRule] | None = None,
        fuzzy_threshold: float = 0.86,
        fuzzy_margin: float = 0.04,
        min_confidence: float = 0.75,
        llm_mapper: Callable[[str, StatementType, list[tuple[str, str]]], tuple[str | None, float, str]]
        | None = None,
    ) -> None:
        self.taxonomy = taxonomy or load_taxonomy()
        self.rules = tuple(rules) if rules is not None else load_label_rules()
        self.fuzzy_threshold = fuzzy_threshold
        self.fuzzy_margin = fuzzy_margin
        self.min_confidence = min_confidence
        self.llm_mapper = llm_mapper
        self._rules_sorted = sorted(self.rules, key=lambda r: -r.priority)

    # --------------------------------------------------------------- public API
    def map_xbrl(self, concept_qname: str, statement: StatementType) -> MappingDecision:
        candidates = self.taxonomy.match_xbrl(concept_qname)
        if not candidates:
            return MappingDecision(
                None, MappingMethod.UNMAPPED, 0.0, 0.0, [], f"xbrl concept {concept_qname} not in taxonomy"
            )
        if statement is not StatementType.UNKNOWN:
            scoped = [c for c in candidates if c.statement == statement]
            if not scoped:
                return MappingDecision(
                    None,
                    MappingMethod.UNMAPPED,
                    0.0,
                    0.0,
                    [(c.name, 1.0) for c in candidates],
                    f"xbrl concept {concept_qname} belongs to {candidates[0].statement.value}, not {statement.value}",
                )
            candidates = scoped
        # A tag reused across statements (e.g. NetIncomeLoss in IS and CF) is resolved
        # by statement priority and flagged as ambiguous rather than silently picked.
        priority = {StatementType.INCOME_STATEMENT: 0, StatementType.BALANCE_SHEET: 1, StatementType.CASH_FLOW_STATEMENT: 2}
        candidates.sort(key=lambda c: priority.get(c.statement, 9))
        concept = candidates[0]
        ambiguous = len(candidates) > 1
        return MappingDecision(
            concept.name,
            MappingMethod.XBRL_CONCEPT,
            0.85 if ambiguous else 1.0,
            1.0,
            [(c.name, 1.0) for c in candidates],
            f"xbrl concept {concept_qname} -> {concept.name}" + (" (statement ambiguous)" if ambiguous else ""),
            concept,
        )

    def map_label(self, label: str, statement: StatementType) -> MappingDecision:
        key = _singular_token(normalize_label(label))
        if not key:
            return MappingDecision(None, MappingMethod.UNMAPPED, 0.0, 0.0, [], "empty label")

        rule_hit = self._match_rule(key, statement)
        exact_hit = self._match_exact(key, statement)

        # Precedence: a curated exact synonym is the most precise signal we have.
        if exact_hit is not None:
            concept, _ambiguous = exact_hit
            return MappingDecision(
                concept.name,
                MappingMethod.EXACT_LABEL,
                0.98,
                1.0,
                [(concept.name, 1.0)],
                f"exact synonym match '{key}'",
                concept,
            )

        if rule_hit is not None:
            concept, rule, confidence = rule_hit
            return MappingDecision(
                concept.name,
                MappingMethod.SYNONYM,
                confidence,
                confidence,
                [(concept.name, confidence)],
                f"rule {rule.id}",
                concept,
            )

        if exact_hit is not None:
            concept, _ = exact_hit
            return MappingDecision(
                concept.name,
                MappingMethod.EXACT_LABEL,
                0.98,
                1.0,
                [(concept.name, 1.0)],
                f"exact synonym match '{key}'",
                concept,
            )

        fuzzy = self._match_fuzzy(key, statement)
        if fuzzy is not None:
            concept, score, confidence, candidates = fuzzy
            return MappingDecision(
                concept.name,
                MappingMethod.FUZZY,
                confidence,
                score,
                candidates,
                f"fuzzy match {score:.3f}",
                concept,
            )

        if self.llm_mapper is not None:
            candidates = self._llm_candidates(key, statement)
            if candidates:
                name, conf, reason = self.llm_mapper(label, statement, [(c.name, c.label) for c in candidates])
                if name:
                    concept = self.taxonomy.get(name)
                    if concept is not None and concept.statement == statement:
                        capped = min(conf, 0.9)
                        if capped >= self.min_confidence:
                            return MappingDecision(
                                concept.name,
                                MappingMethod.LLM,
                                capped,
                                capped,
                                [(concept.name, capped)],
                                f"llm: {reason}",
                                concept,
                            )

        return MappingDecision(
            None,
            MappingMethod.UNMAPPED,
            0.0,
            0.0,
            [(c, s) for c, s in self._fuzzy_scores(key, statement)[:3]],
            "no deterministic or LLM match",
        )

    # ------------------------------------------------------------------ internals
    def _match_exact(self, key: str, statement: StatementType) -> tuple[Concept, bool] | None:
        hits = [c for c in self.taxonomy.match_label(key) if c.statement == statement]
        if not hits:
            return None
        return hits[0], len(hits) > 1

    def _match_rule(self, key: str, statement: StatementType) -> tuple[Concept, LabelRule, float] | None:
        toks = frozenset(key.split())
        if not toks:
            return None
        for rule in self._rules_sorted:
            if rule.statement != statement:
                continue
            if not rule.all_of.issubset(toks):
                continue
            if rule.any_of and not (rule.any_of & toks):
                continue
            if rule.none_of and (rule.none_of & toks):
                continue
            concept = self.taxonomy.get(rule.concept)
            if concept is None or concept.statement != statement:
                continue
            # Confidence shrinks with rule specificity: 0.95 base, -0.01 per extra token.
            confidence = max(0.80, 0.95 - 0.01 * (len(toks) - len(rule.all_of)))
            return concept, rule, round(confidence, 3)
        return None

    def _fuzzy_scores(self, key: str, statement: StatementType) -> list[tuple[str, float]]:
        scored: list[tuple[str, float]] = []
        seen: dict[str, float] = {}
        for concept in self.taxonomy.by_statement(statement):
            best = 0.0
            for candidate in (concept.name.replace("_", " "), concept.label, *concept.synonyms):
                score = difflib.SequenceMatcher(None, key, _singular_token(normalize_label(candidate))).ratio()
                best = max(best, score)
            prev = seen.get(concept.name, 0.0)
            if best > prev:
                seen[concept.name] = best
        scored = sorted(seen.items(), key=lambda kv: -kv[1])
        return scored

    def _match_fuzzy(
        self, key: str, statement: StatementType
    ) -> tuple[Concept, float, float, list[tuple[str, float]]] | None:
        scored = self._fuzzy_scores(key, statement)
        if not scored:
            return None
        best_name, best_score = scored[0]
        runner = scored[1][1] if len(scored) > 1 else 0.0
        if best_score < self.fuzzy_threshold:
            return None
        if best_score - runner < self.fuzzy_margin:
            return None
        concept = self.taxonomy.get(best_name)
        if concept is None:
            return None
        if not self._overlaps(key, concept):
            return None
        confidence = round(min(0.95, 0.6 + 0.4 * (best_score - self.fuzzy_threshold) / (1 - self.fuzzy_threshold)), 3)
        return concept, round(best_score, 4), confidence, scored[:3]

    @staticmethod
    def _overlaps(key: str, concept: Concept) -> bool:
        """Reject fuzzy hits that share no meaningful token with the label."""
        tokens = set(key.split())
        for candidate in (concept.name.replace("_", " "), concept.label, *concept.synonyms):
            cand = set(_singular_token(normalize_label(candidate)).split())
            if not cand:
                continue
            if len(tokens & cand) / len(cand) >= 0.6:
                return True
        return False

    def _llm_candidates(self, key: str, statement: StatementType) -> list[Concept]:
        scored = self._fuzzy_scores(key, statement)
        out: list[Concept] = []
        for name, _score in scored[:8]:
            c = self.taxonomy.get(name)
            if c is not None:
                out.append(c)
        return out

    # ------------------------------------------------------------- bulk helpers
    def map_labels(
        self, labels: Iterable[tuple[str, StatementType]]
    ) -> list[MappingDecision]:
        return [self.map_label(label, stmt) for label, stmt in labels]


@lru_cache(maxsize=4)
def load_label_rules(path: str | None = None) -> tuple[LabelRule, ...]:
    p = Path(path) if path else data_dir() / "mapping" / "label_rules.yaml"
    if not p.exists():
        return ()
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    rules: list[LabelRule] = []
    for r in raw.get("rules", []):
        rules.append(
            LabelRule(
                id=r["id"],
                statement=StatementType(r.get("statement", "unknown")),
                all_of=frozenset(_singular_token(normalize_label(t)) for t in r.get("all_of", [])),
                any_of=frozenset(_singular_token(normalize_label(t)) for t in r.get("any_of", [])),
                none_of=frozenset(_singular_token(normalize_label(t)) for t in r.get("none_of", [])),
                concept=r["concept"],
                priority=int(r.get("priority", 0)),
            )
        )
    return tuple(rules)


__all__ = ["CanonicalMapper", "LabelRule", "MappingDecision", "load_label_rules", "tokens_of"]
