"""个人私有知识库端点（V1.1_API_DESIGN.md §三.3）。

C-ROUTER-WIRING@1：变量 `personal_knowledge_router`，prefix `/api/v1/personal/knowledge`，
由 T9 在 main.py 装配。所有端点强制 `owner_id == current_user.id`（service 层实现），
非本人或已软删资源一律 404。

上传顺序固定：扩展名校验 → 声明大小校验 → **配额预检** → 读取文件流 → 落库写盘，
超限在读取流之前失败，保证 0 落库、0 写盘。
"""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_client_ip, get_current_user
from app.common.exceptions import BadRequestError
from app.common.schemas import Envelope, PageData
from app.core.config import settings
from app.core.database import get_db
from app.models import User
from app.modules.knowledge.parsers import (
    InvalidContentTypeError,
    validate_magic_bytes,
)
from app.modules.knowledge.service import read_upload_limited
from app.modules.personal.knowledge_service import PersonalKnowledgeService

personal_knowledge_router = APIRouter(
    prefix="/api/v1/personal/knowledge",
    tags=["personal-knowledge"],
)


class PersonalDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_name: str
    file_name: str
    file_ext: str
    file_size_bytes: int
    knowledge_scope: str
    permission: str
    processing_status: str
    chunk_count: int
    error_message: str | None
    indexed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class PersonalChunkPreviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    chunk_index: int
    page_number: int | None
    content: str


class PersonalDocumentDetailOut(PersonalDocumentOut):
    # ORM 对象不含该字段，接口层查询切片后回填
    chunk_previews: list[PersonalChunkPreviewOut] = []


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _service(db: AsyncSession, user: User) -> PersonalKnowledgeService:
    return PersonalKnowledgeService(db, str(user.tenant_id), str(user.id))


@personal_knowledge_router.get(
    "/documents", response_model=Envelope[PageData[PersonalDocumentOut]]
)
async def list_documents(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    documents, total = await _service(db, user).list_documents(
        page=page, page_size=page_size
    )
    return Envelope(
        code="OK",
        message="查询成功",
        data=PageData(items=documents, total=total, page=page, page_size=page_size),
        request_id=_request_id(request),
    )


@personal_knowledge_router.post(
    "/documents", response_model=Envelope[PersonalDocumentOut]
)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    title: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    service = _service(db, user)
    file_name = file.filename or ""
    # 以下三步都在读取文件流之前完成：非法格式 400、超单文件 413、配额超限 429
    service.validate_file_name(file_name)
    service.ensure_file_size(getattr(file, "size", None))
    await service.precheck_quota()

    file_bytes = await read_upload_limited(
        file, max_bytes=settings.MAX_UPLOAD_MB * 1024 * 1024
    )
    ext = file_name.rsplit(".", 1)[-1]
    try:
        validate_magic_bytes(file_bytes, ext)
    except InvalidContentTypeError as exc:
        raise BadRequestError(str(exc)) from exc
    document = await service.upload_document(
        file_bytes=file_bytes, file_name=file_name, title=title
    )
    return Envelope(
        code="OK",
        message="上传成功，已提交异步解析与向量化",
        data=document,
        request_id=_request_id(request),
    )


@personal_knowledge_router.get(
    "/documents/{document_id}",
    response_model=Envelope[PersonalDocumentDetailOut],
)
async def get_document(
    request: Request,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    document, chunks = await _service(db, user).get_document(document_id)
    data = PersonalDocumentDetailOut.model_validate(document)
    data.chunk_previews = [
        PersonalChunkPreviewOut.model_validate(chunk) for chunk in chunks
    ]
    return Envelope(
        code="OK",
        message="查询成功",
        data=data,
        request_id=_request_id(request),
    )


@personal_knowledge_router.post(
    "/documents/{document_id}/reindex",
    response_model=Envelope[PersonalDocumentOut],
)
async def reindex_document(
    request: Request,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    document = await _service(db, user).reindex_document(document_id)
    return Envelope(
        code="OK",
        message="已重新投递解析与向量化任务",
        data=document,
        request_id=_request_id(request),
    )


@personal_knowledge_router.delete(
    "/documents/{document_id}", response_model=Envelope[None]
)
async def delete_document(
    request: Request,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await _service(db, user).delete_document(document_id)
    return Envelope(
        code="OK",
        message="删除成功",
        data=None,
        request_id=_request_id(request),
    )