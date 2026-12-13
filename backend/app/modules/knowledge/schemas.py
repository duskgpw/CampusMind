"""知识库管理 Schema（API_SPECIFICATION.md §7.2）。字段集合禁止增删。"""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class KnowledgeCategoryCreate(BaseModel):
    name: str
    code: str
    sort_order: int = 0
    description: str | None = None


class KnowledgeCategoryUpdate(BaseModel):
    name: str | None = None
    code: str | None = None
    sort_order: int | None = None
    description: str | None = None


class KnowledgeCategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    code: str
    sort_order: int
    description: str | None
    created_at: datetime


class KnowledgeDocumentUpdate(BaseModel):
    title: str | None = None
    category_id: uuid.UUID | None = None
    source_url: str | None = None
    publisher: str | None = None
    published_at: date | None = None
    effective_status: Literal["ACTIVE", "INACTIVE", "EXPIRED"] | None = None
    expires_at: datetime | None = None


class KnowledgeChunkPreviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    chunk_index: int
    page_number: int | None
    content: str
    token_count: int


class KnowledgeDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    category_id: uuid.UUID | None
    title: str
    file_name: str
    file_ext: str
    file_size_bytes: int
    processing_status: str
    effective_status: str
    chunk_count: int
    source_url: str | None
    publisher: str | None
    published_at: date | None
    expires_at: datetime | None
    error_message: str | None
    indexed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class KnowledgeDocumentDetailOut(KnowledgeDocumentOut):
    # ORM 对象不含该字段，接口层查询 chunk 后回填；默认空列表保证 model_validate 可过
    chunk_previews: list[KnowledgeChunkPreviewOut] = []

class ReindexAllOut(BaseModel):
    queued: int