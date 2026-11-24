"""Read the plan model connection settings separately from the Reader settings."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator


class VllmConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str
    model: str = Field(min_length=1)
    api_key_env: str | None = None
    temperature: float = Field(default=0.0, ge=0, le=2)
    top_k: int | None = Field(default=None, ge=-1)
    top_p: float | None = Field(default=None, gt=0, le=1)
    max_tokens: int = Field(default=2048, ge=1)
    connect_timeout: float = Field(default=5, gt=0, le=60)
    read_timeout: float = Field(default=120, gt=0, le=300)
    draft_steps: int = Field(default=8, ge=1, le=60)
    audit_steps: int = Field(default=18, ge=2, le=100)
    phase_timeout: int = Field(default=300, ge=1, le=3600)

    @model_validator(mode="before")
    @classmethod
    def normalize_sampling_keys(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        data = value.copy()
        for alias, field in (("topk", "top_k"), ("topp", "top_p")):
            if alias in data:
                alias_value = data.pop(alias)
                data.setdefault(field, alias_value)
        return data

    @field_validator("base_url")
    @classmethod
    def valid_api_base(cls, value: str) -> str:
        try:
            url = urlsplit(value)
        except ValueError:
            raise ValueError("base_url 地址格式不正确") from None
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("base_url 必须是 HTTP(S) 地址")
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("base_url 不能携带认证信息、查询参数或片段")
        return value.rstrip("/")

    @property
    def api_key(self) -> str | None:
        return os.getenv(self.api_key_env) if self.api_key_env else None


def load_vllm_config() -> VllmConfig:
    default_path = Path(__file__).resolve().parents[3] / "vllm_config.yaml"
    configured = os.getenv("FINREADER_VLLM_CONFIG")
    path = Path(configured).expanduser() if configured else default_path
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return VllmConfig.model_validate(data)
    except ValidationError as exc:
        details = []
        for error in exc.errors(include_input=False, include_context=False, include_url=False):
            field = ".".join(map(str, error["loc"])) or "YAML 根节点"
            reason = "未识别的配置字段" if error["type"] == "extra_forbidden" else error["msg"]
            details.append(f"{field} {reason}（{error['type']}）")
        raise ValueError(f"无法读取计划模型配置 {path.name}（ValidationError）。{'。'.join(details)}") from None
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"无法读取计划模型配置 {path.name}（{type(exc).__name__}）") from exc
