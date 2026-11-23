"""Runtime configuration (env / .env driven, safe defaults, everything overridable)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FINREADER_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- LLM ---------------------------------------------------------------
    use_llm: Literal["auto", "on", "off"] = "auto"
    deepseek_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("DEEPSEEK_API_KEY", "FINREADER_DEEPSEEK_API_KEY"),
    )
    llm_base_url: str = Field(
        default="https://api.deepseek.com",
        validation_alias=AliasChoices("DEEPSEEK_BASE_URL", "FINREADER_LLM_BASE_URL"),
    )
    llm_model: str = Field(
        default="deepseek-chat", validation_alias=AliasChoices("DEEPSEEK_MODEL", "FINREADER_LLM_MODEL")
    )
    llm_temperature: float = 0.0
    llm_max_tokens: int = 1024
    llm_timeout_s: float = 60.0
    llm_max_retries: int = 1
    llm_max_calls_per_run: int = 40
    price_input_per_mtok: float = 0.27
    price_output_per_mtok: float = 1.10

    # --- pipeline ----------------------------------------------------------
    max_retries: int = Field(default=2, ge=0, le=5)
    agent_enabled: bool = True
    agent_mode: Literal["deterministic", "llm"] = "deterministic"
    max_agent_steps: int = Field(default=6, ge=0, le=20)
    review_mode: Literal["auto", "interactive", "skip"] = "auto"
    max_pages: int | None = Field(default=None, ge=1, description="Cap pages parsed (None = all)")
    fuzzy_threshold: float = Field(default=0.86, ge=0.5, le=1.0)
    min_mapping_confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    min_coverage: float = Field(default=0.6, ge=0.0, le=1.0)
    ocr_provider: Literal["none", "tesseract"] = "none"
    data_dir: Path | None = None
    output_dir: Path = Path("out")
    log_level: str = "INFO"

    def llm_enabled(self) -> bool:
        if self.use_llm == "off":
            return False
        return bool(self.deepseek_api_key)

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        return round(
            prompt_tokens / 1_000_000 * self.price_input_per_mtok
            + completion_tokens / 1_000_000 * self.price_output_per_mtok,
            6,
        )


__all__ = ["Settings"]
