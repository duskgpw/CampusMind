"""通知模块请求 / 响应 Schema（API_SPECIFICATION.md §5.1）。"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class NoticeCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    # 通知正文限长 50000 字符（任务交付硬约束）
    content: str = Field(min_length=1, max_length=50000)
    category: str = Field(default="综合通知", min_length=1, max_length=64)
    expires_at: datetime | None = None


class NoticeUpdate(BaseModel):
    # 除 expires_at 外均为「None = 不修改」；expires_at 依据 model_fields_set 判定，显式传 null 表示清除
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=50000)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    expires_at: datetime | None = None
    is_pinned: bool | None = None
    status: Literal['PUBLISHED', 'OFFLINE'] | None = None


class NoticeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    content: str
    category: str
    status: str
    is_pinned: bool
    expires_at: datetime | None
    author_name: str | None = None
    published_at: datetime
    created_at: datetime
    updated_at: datetime