"""AI 模型配置管理 Schema（API_SPECIFICATION.md §7.4）。

api_key 仅出现在请求体中；任何响应一律只返回掩码 api_key_preview，绝无明文 Key。
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.net_guard import validate_base_url_literal


class AiModelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    model_type: Literal["CHAT", "EMBEDDING"]
    provider: str = Field(default="openai_compatible", max_length=64)
    base_url: str = Field(min_length=1, max_length=512)
    model_name: str = Field(min_length=1, max_length=128)
    api_key: str = Field(min_length=1)
    priority_role: Literal["PRIMARY", "BACKUP", "DISABLED"] = "DISABLED"
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, gt=0)
    timeout_seconds: int | None = Field(default=None, ge=1, le=300)
    input_price_per_1k: float | None = Field(default=None, ge=0)
    output_price_per_1k: float | None = Field(default=None, ge=0)

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str) -> str:
        validate_base_url_literal(value)
        return value


class AiModelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    model_type: Literal["CHAT", "EMBEDDING"] | None = None
    provider: str | None = Field(default=None, max_length=64)
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    model_name: str | None = Field(default=None, min_length=1, max_length=128)
    # None 或空串 = 保持原加密 Key 不变（API_SPEC §7.4 PATCH 语义）
    api_key: str | None = None
    priority_role: Literal["PRIMARY", "BACKUP", "DISABLED"] | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, gt=0)
    timeout_seconds: int | None = Field(default=None, ge=1, le=300)
    input_price_per_1k: float | None = Field(default=None, ge=0)
    output_price_per_1k: float | None = Field(default=None, ge=0)

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        validate_base_url_literal(value)
        return value


class AiModelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    model_type: str
    provider: str
    base_url: str
    model_name: str
    api_key_preview: str
    priority_role: str
    temperature: float
    max_tokens: int
    timeout_seconds: int
    input_price_per_1k: float
    output_price_per_1k: float
    updated_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class AiModelTestResult(BaseModel):
    success: bool
    latency_ms: int
    message: str