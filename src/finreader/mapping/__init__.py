"""Canonical mapping: taxonomy, deterministic rules, optional LLM adjudication."""

from .rules import CanonicalMapper, LabelRule, MappingDecision, load_label_rules
from .taxonomy import Concept, Taxonomy, load_taxonomy, normalize_label

__all__ = [
    "CanonicalMapper",
    "Concept",
    "LabelRule",
    "MappingDecision",
    "Taxonomy",
    "load_label_rules",
    "load_taxonomy",
    "normalize_label",
]
