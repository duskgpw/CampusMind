"""FAQ 与办事指南模块请求 / 响应 Schema（API_SPECIFICATION.md §5.2、§7.3）。"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _normalize_external_link(value: str | None) -> str | None:
    """外链仅允许 http(s)://，空串归 None；用于防止 javascript: 等协议注入。"""
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if not (stripped.startswith("http://") or stripped.startswith("https://")):
        raise ValueError("external_link 仅允许以 http:// 或 https:// 开头的 URL")
    return stripped


class FaqCreate(BaseModel):
    category: str = Field(default="常见问题", min_length=1, max_length=64)
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(min_length=1)
    sort_order: int = Field(default=0, ge=0)
    status: Literal["PUBLISHED", "OFFLINE"] = "PUBLISHED"


class FaqUpdate(BaseModel):
    # 均为「None = 不修改」
    category: str | None = Field(default=None, min_length=1, max_length=64)
    question: str | None = Field(default=None, min_length=1, max_length=500)
    answer: str | None = Field(default=None, min_length=1)
    sort_order: int | None = Field(default=None, ge=0)
    status: Literal["PUBLISHED", "OFFLINE"] | None = None


class FaqOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    category: str
    question: str
    answer: str
    sort_order: int
    status: str
    created_at: datetime
    updated_at: datetime


class GuideCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    category: str = Field(default="教务办事", min_length=1, max_length=64)
    department: str = Field(min_length=1, max_length=128)
    target_roles: str = Field(default="全体师生", min_length=1, max_length=64)
    summary: str | None = Field(default=None, max_length=500)
    process_content: str = Field(min_length=1)
    external_link: str | None = Field(default=None, max_length=1024)
    sort_order: int = Field(default=0, ge=0)
    status: Literal["PUBLISHED", "OFFLINE"] = "PUBLISHED"

    @field_validator("external_link")
    @classmethod
    def _validate_external_link(cls, value: str | None) -> str | None:
        return _normalize_external_link(value)


class GuideUpdate(BaseModel):
    # summary / external_link 依据 model_fields_set 判定，显式传 null 表示清除；其余「None = 不修改」
    title: str | None = Field(default=None, min_length=1, max_length=200)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    department: str | None = Field(default=None, min_length=1, max_length=128)
    target_roles: str | None = Field(default=None, min_length=1, max_length=64)
    summary: str | None = Field(default=None, max_length=500)
    process_content: str | None = Field(default=None, min_length=1)
    external_link: str | None = Field(default=None, max_length=1024)
    sort_order: int | None = Field(default=None, ge=0)
    status: Literal["PUBLISHED", "OFFLINE"] | None = None

    @field_validator("external_link")
    @classmethod
    def _validate_external_link(cls, value: str | None) -> str | None:
        return _normalize_external_link(value)


class GuideOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    category: str
    department: str
    target_roles: str
    summary: str | None
    process_content: str
    external_link: str | None
    sort_order: int
    status: str
    created_at: datetime
    updated_at: datetime