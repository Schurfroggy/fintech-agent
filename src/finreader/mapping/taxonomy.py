"""Canonical taxonomy loading and label normalization."""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Sequence

import yaml

from ..models import ConsolidationScope, PeriodType, StatementType

_PUNCT_RE = re.compile(r"[^a-z0-9]+")
_PAREN_NOISE_RE = re.compile(r"\((?:note\s*)?\d+[a-z]?\)|\[[^\]]{0,3}\]")
_WS_RE = re.compile(r"\s+")


def normalize_label(text: str) -> str:
    """Normalize a line label into a comparable key.

    ``"Total assets (Note 5) $ "`` -> ``"total assets"``
    """
    if not text:
        return ""
    s = unicodedata.normalize("NFKD", text)
    s = s.replace("&", " and ").replace("\u2019", "'").replace("\u2013", "-")
    s = s.lower()
    s = _PAREN_NOISE_RE.sub(" ", s)
    s = _PUNCT_RE.sub(" ", s)
    return _WS_RE.sub(" ", s).strip()


def _singularize(key: str) -> str:
    """Very small, deliberately conservative singularizer for the last token."""
    tokens = key.split()
    if not tokens:
        return key
    last = tokens[-1]
    if len(last) > 3 and last.endswith("ies"):
        tokens[-1] = last[:-3] + "y"
    elif len(last) > 3 and last.endswith("s") and not last.endswith("ss"):
        tokens[-1] = last[:-1]
    return " ".join(tokens)


@dataclass(frozen=True)
class Concept:
    name: str
    statement: StatementType
    period_type: PeriodType
    label: str
    required: bool
    synonyms: tuple[str, ...]
    xbrl: tuple[str, ...] = ()
    notes: str | None = None
    aliases: tuple[str, ...] = field(default_factory=tuple)

    @property
    def all_labels(self) -> tuple[str, ...]:
        return (normalize_label(self.label), *self.aliases)


class Taxonomy:
    """In-memory index over the canonical concepts."""

    def __init__(self, concepts: Sequence[Concept], version: str = "unknown") -> None:
        self.version = version
        self.concepts: tuple[Concept, ...] = tuple(concepts)
        self._by_name = {c.name: c for c in self.concepts}
        self._by_xbrl: dict[str, list[Concept]] = {}
        self._by_label: dict[str, list[Concept]] = {}
        for c in self.concepts:
            for tag in c.xbrl:
                for key in (tag.lower(), tag.split(":")[-1].lower()):
                    bucket = self._by_xbrl.setdefault(key, [])
                    if c not in bucket:
                        bucket.append(c)
            for syn in (*c.synonyms, c.label):
                for key in {normalize_label(syn), _singularize(normalize_label(syn))}:
                    if key:
                        self._by_label.setdefault(key, []).append(c)

    # ------------------------------------------------------------------ lookups
    def get(self, name: str) -> Concept | None:
        return self._by_name.get(name)

    def by_statement(self, statement: StatementType) -> list[Concept]:
        return [c for c in self.concepts if c.statement == statement]

    def required(self, statement: StatementType) -> list[Concept]:
        return [c for c in self.concepts if c.statement == statement and c.required]

    def match_xbrl(self, concept: str) -> list[Concept]:
        """All canonical concepts that declare this XBRL tag (order: taxonomy order)."""
        key = concept.strip().lower()
        return list(self._by_xbrl.get(key) or self._by_xbrl.get(key.split(":")[-1]) or [])

    def match_label(self, label: str) -> list[Concept]:
        key = normalize_label(label)
        if not key:
            return []
        hit = self._by_label.get(key)
        if hit:
            return hit
        # singular/plural tolerance
        return self._by_label.get(_singularize(key), [])

    def label_index(self) -> dict[str, list[Concept]]:
        return self._by_label

    def coverage(self, statement: StatementType, present: Iterable[str]) -> float:
        req = self.required(statement)
        if not req:
            return 1.0
        present_set = set(present)
        return round(sum(1 for c in req if c.name in present_set) / len(req), 4)


def data_dir() -> Path:
    env = os.environ.get("FINREADER_DATA_DIR")
    if env:
        return Path(env).expanduser().resolve()
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "data"
        if (candidate / "canonical" / "canonical_taxonomy.yaml").exists():
            return candidate
    return Path.cwd() / "data"


def default_taxonomy_path() -> Path:
    return data_dir() / "canonical" / "canonical_taxonomy.yaml"


def _parse_concept(raw: dict) -> Concept:
    statement = StatementType(raw["statement"])
    period_type = PeriodType(raw["period_type"])
    synonyms = tuple(normalize_label(s) for s in raw.get("synonyms", []) if s)
    aliases = tuple(normalize_label(a) for a in raw.get("aliases", []) if a)
    return Concept(
        name=raw["name"],
        statement=statement,
        period_type=period_type,
        label=raw["label"],
        required=bool(raw.get("required", False)),
        synonyms=synonyms,
        xbrl=tuple(raw.get("xbrl", [])),
        notes=raw.get("notes"),
        aliases=aliases,
    )


@lru_cache(maxsize=4)
def load_taxonomy(path: str | None = None) -> Taxonomy:
    p = Path(path) if path else default_taxonomy_path()
    if not p.exists():
        raise FileNotFoundError(f"canonical taxonomy not found: {p}")
    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    concepts = [_parse_concept(c) for c in raw.get("concepts", [])]
    names = [c.name for c in concepts]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        raise ValueError(f"duplicate canonical names in taxonomy: {sorted(dupes)}")
    return Taxonomy(concepts, version=str(raw.get("version", "unknown")))


__all__ = [
    "Concept",
    "Taxonomy",
    "data_dir",
    "default_taxonomy_path",
    "load_taxonomy",
    "normalize_label",
    "ConsolidationScope",
]
