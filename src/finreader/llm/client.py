"""The only place in the codebase that talks to an LLM.

Design constraints:
* One narrow interface (``complete_json``) so the provider is swappable and tests
  can inject a fake.
* Every call is billed against a per-run budget (``llm_max_calls_per_run``).
* The LLM never invents numbers: it only adjudicates labels against a *closed*
  candidate list, and returns ``null`` when nothing fits.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from ..config import Settings
from ..models import LLMUsage

T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(RuntimeError):
    """Raised when an LLM call is attempted without configuration."""


class LLMBudgetExceeded(RuntimeError):
    pass


class LLMClientProtocol(Protocol):
    @property
    def enabled(self) -> bool: ...

    def complete_json(
        self,
        system: str,
        user: str,
        schema: type[T],
        *,
        purpose: str = "unknown",
    ) -> tuple[T | None, LLMUsage]: ...


@dataclass
class _Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0


class DeepSeekLLMClient:
    """OpenAI-compatible DeepSeek client with JSON-mode parsing."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._chat: Any | None = None
        self.calls = 0
        self.usage = LLMUsage(model=settings.llm_model, provider="deepseek")
        self._enabled = settings.llm_enabled()

    @property
    def enabled(self) -> bool:
        return self._enabled

    def _client(self) -> Any:
        if self._chat is None:
            from langchain_openai import ChatOpenAI

            self._chat = ChatOpenAI(
                model=self.settings.llm_model,
                api_key=self.settings.deepseek_api_key,
                base_url=self.settings.llm_base_url,
                temperature=self.settings.llm_temperature,
                max_tokens=self.settings.llm_max_tokens,
                timeout=self.settings.llm_timeout_s,
                max_retries=self.settings.llm_max_retries,
                model_kwargs={"response_format": {"type": "json_object"}},
            )
        return self._chat

    def complete_json(
        self,
        system: str,
        user: str,
        schema: type[T],
        *,
        purpose: str = "unknown",
    ) -> tuple[T | None, LLMUsage]:
        if not self._enabled:
            raise LLMUnavailable("LLM is disabled (no API key or use_llm=off)")
        if self.calls >= self.settings.llm_max_calls_per_run:
            raise LLMBudgetExceeded(f"per-run LLM call budget ({self.settings.llm_max_calls_per_run}) exhausted")

        from langchain_core.messages import HumanMessage, SystemMessage

        self.calls += 1
        messages = [SystemMessage(content=system), HumanMessage(content=user)]
        response = self._client().invoke(messages)
        text = response.content if isinstance(response.content, str) else str(response.content)

        meta = getattr(response, "response_metadata", {}) or {}
        token_usage = meta.get("token_usage") or meta.get("usage") or {}
        prompt_tokens = int(token_usage.get("prompt_tokens", 0) or 0)
        completion_tokens = int(token_usage.get("completion_tokens", 0) or 0)
        call_usage = LLMUsage(
            calls=1,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            estimated_cost_usd=self.settings.cost(prompt_tokens, completion_tokens),
            model=self.settings.llm_model,
            provider="deepseek",
        )
        self.usage = self.usage.merge(call_usage)

        parsed = _parse_json_payload(text, schema)
        return parsed, call_usage


def _parse_json_payload(text: str, schema: type[T]) -> T | None:
    """Tolerate code fences / prose around the JSON object."""
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = candidate.strip("`")
        if candidate.lower().startswith("json"):
            candidate = candidate[4:]
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end == -1:
        return None
    payload: dict[str, Any]
    try:
        payload = json.loads(candidate[start : end + 1])
    except json.JSONDecodeError:
        return None
    try:
        return schema.model_validate(payload)
    except ValidationError:
        return None


class NullLLMClient:
    """Used when the LLM is disabled; every call is a no-op."""

    enabled = False

    def complete_json(self, system: str, user: str, schema: type[T], *, purpose: str = "unknown"):  # noqa: D401
        return None, LLMUsage()


__all__ = [
    "DeepSeekLLMClient",
    "LLMBudgetExceeded",
    "LLMClientProtocol",
    "LLMUnavailable",
    "NullLLMClient",
    "_parse_json_payload",
]
