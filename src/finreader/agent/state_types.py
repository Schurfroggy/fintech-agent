"""Minimal dependency bundle for the agent layer (avoids importing graph/)."""

from __future__ import annotations

from dataclasses import dataclass

from ..config import Settings
from ..llm.client import LLMClientProtocol
from ..mapping import CanonicalMapper


@dataclass(frozen=True)
class ToolContext:
    settings: Settings
    mapper: CanonicalMapper
    llm: LLMClientProtocol
