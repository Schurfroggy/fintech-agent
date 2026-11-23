"""Canonical concept registry (the vocabulary of the Reader contract).

FinReporting owns extraction; this module only declares which concepts the
contract recognises and which are mandatory per statement (used for coverage).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Sequence

import yaml

from .models import PeriodType, StatementType


@dataclass(frozen=True)
class Concept:
    name: str
    statement: StatementType
    period_type: PeriodType
    label: str
    required: bool
    synonyms: tuple[str, ...] = ()
    xbrl: tuple[str, ...] = ()
    notes: str | None = None


class Taxonomy:
    def __init__(self, concepts: Sequence[Concept], version: str = "unknown") -> None:
        self.version = version
        self.concepts: tuple[Concept, ...] = tuple(concepts)
        self._by_name = {c.name: c for c in self.concepts}

    def get(self, name: str) -> Concept | None:
        return self._by_name.get(name)

    def by_statement(self, statement: StatementType) -> list[Concept]:
        return [c for c in self.concepts if c.statement == statement]

    def required(self, statement: StatementType) -> list[Concept]:
        return [c for c in self.concepts if c.statement == statement and c.required]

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
    return Concept(
        name=raw["name"],
        statement=StatementType(raw["statement"]),
        period_type=PeriodType(raw["period_type"]),
        label=raw["label"],
        required=bool(raw.get("required", False)),
        synonyms=tuple(raw.get("synonyms", [])),
        xbrl=tuple(raw.get("xbrl", [])),
        notes=raw.get("notes"),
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
        raise ValueError(f"duplicate canonical names: {sorted(dupes)}")
    return Taxonomy(concepts, version=str(raw.get("version", "unknown")))


__all__ = [
    "Concept",
    "Taxonomy",
    "data_dir",
    "default_taxonomy_path",
    "load_taxonomy",
]
