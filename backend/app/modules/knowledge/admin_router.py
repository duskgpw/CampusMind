"""知识库管理端点（API_SPECIFICATION.md §7.2）。

C-ROUTER-WIRING@1：变量 admin_knowledge_router，prefix /api/v1/admin/knowledge，
由 T11 装配。全局 ADMIN 守卫；写操作审计在 service 层事务内完成。
所有正常响应由端点自行返回统一包络（T1 main.py 无自动包装中间件，
错误路径仅 raise AppError 由全局异常处理器包装）。
"""

import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_client_ip, get_current_user, require_roles
from app.common.schemas import Envelope, PageData
from app.core.config import settings
from app.core.database import get_db
from app.models import User
from app.modules.knowledge.schemas import (
    KnowledgeCategoryCreate,
    KnowledgeCategoryOut,
    KnowledgeCategoryUpdate,
    KnowledgeChunkPreviewOut,
    KnowledgeDocumentDetailOut,
    KnowledgeDocumentOut,
    KnowledgeDocumentUpdate,
    ReindexAllOut,
)
from app.modules.knowledge.service import KnowledgeService, read_upload_limited

admin_knowledge_router = APIRouter(
    prefix="/api/v1/admin/knowledge",
    tags=["admin-knowledge"],
    dependencies=[Depends(require_roles("ADMIN"))],
)


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)





def _service(db: AsyncSession, user: User) -> KnowledgeService:
    return KnowledgeService(db, str(user.tenant_id))


# ---------- 分类管理 ----------


@admin_knowledge_router.get(
    "/categories", response_model=Envelope[list[KnowledgeCategoryOut]]
)
async def list_categories(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    categories = await _service(db, user).list_categories()
    return Envelope(
        code="OK",
        message="查询成功",
        data=categories,
        request_id=_request_id(request),
    )


@admin_knowledge_router.post(
    "/categories", response_model=Envelope[KnowledgeCategoryOut]
)
async def create_category(
    request: Request,
    payload: KnowledgeCategoryCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    category = await _service(db, user).create_category(
        payload, actor_id=str(user.id), ip_address=get_client_ip(request)
    )
    return Envelope(
        code="OK",
        message="创建成功",
        data=category,
        request_id=_request_id(request),
    )


@admin_knowledge_router.patch(
    "/categories/{category_id}", response_model=Envelope[KnowledgeCategoryOut]
)
async def update_category(
    request: Request,
    category_id: str,
    payload: KnowledgeCategoryUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    category = await _service(db, user).update_category(
        category_id, payload, actor_id=str(user.id), ip_address=get_client_ip(request)
    )
    return Envelope(
        code="OK",
        message="更新成功",
        data=category,
        request_id=_request_id(request),
    )


@admin_knowledge_router.delete(
    "/categories/{category_id}", response_model=Envelope[None]
)
async def delete_category(
    request: Request,
    category_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await _service(db, user).delete_category(
        category_id, actor_id=str(user.id), ip_address=get_client_ip(request)
    )
    return Envelope(
        code="OK",
        message="删除成功",
        data=None,
        request_id=_request_id(request),
    )


# ---------- 文档管理 ----------


@admin_knowledge_router.get(
    "/documents", response_model=Envelope[PageData[KnowledgeDocumentOut]]
)
async def list_documents(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    category_id: uuid.UUID | None = Query(None),
    processing_status: str | None = Query(None),
    effective_status: str | None = Query(None),
    keyword: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    documents, total = await _service(db, user).list_documents(
        page=page,
        page_size=page_size,
        category_id=str(category_id) if category_id is not None else None,
        processing_status=processing_status,
        effective_status=effective_status,
        keyword=keyword,
    )
    return Envelope(
        code="OK",
        message="查询成功",
        data=PageData(items=documents, total=total, page=page, page_size=page_size),
        request_id=_request_id(request),
    )


@admin_knowledge_router.post(
    "/documents", response_model=Envelope[KnowledgeDocumentOut]
)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(...),
    category_id: uuid.UUID | None = Form(None),
    source_url: str | None = Form(None),
    publisher: str | None = Form(None),
    published_at: date | None = Form(None),
    effective_status: Literal["ACTIVE", "INACTIVE", "EXPIRED"] = Form("ACTIVE"),
    expires_at: datetime | None = Form(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    file_bytes = await read_upload_limited(
        file, max_bytes=settings.MAX_UPLOAD_MB * 1024 * 1024
    )
    document = await _service(db, user).upload_document(
        file_bytes=file_bytes,
        file_name=file.filename or "",
        title=title,
        category_id=str(category_id) if category_id is not None else None,
        source_url=source_url,
        publisher=publisher,
        published_at=published_at,
        effective_status=effective_status,
        expires_at=expires_at,
        uploaded_by=str(user.id),
        ip_address=get_client_ip(request),
    )
    return Envelope(
        code="OK",
        message="上传成功，已提交异步解析与向量化",
        data=document,
        request_id=_request_id(request),
    )


@admin_knowledge_router.get(
    "/documents/{document_id}",
    response_model=Envelope[KnowledgeDocumentDetailOut],
)
async def get_document(
    request: Request,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    document, chunks = await _service(db, user).get_document(document_id)
    data = KnowledgeDocumentDetailOut.model_validate(document)
    data.chunk_previews = [
        KnowledgeChunkPreviewOut.model_validate(chunk) for chunk in chunks
    ]
    return Envelope(
        code="OK",
        message="查询成功",
        data=data,
        request_id=_request_id(request),
    )


@admin_knowledge_router.patch(
    "/documents/{document_id}", response_model=Envelope[KnowledgeDocumentOut]
)
async def update_document(
    request: Request,
    document_id: str,
    payload: KnowledgeDocumentUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    document = await _service(db, user).update_document(
        document_id, payload, actor_id=str(user.id), ip_address=get_client_ip(request)
    )
    return Envelope(
        code="OK",
        message="更新成功",
        data=document,
        request_id=_request_id(request),
    )


@admin_knowledge_router.post(
    "/documents/{document_id}/reindex",
    response_model=Envelope[KnowledgeDocumentOut],
)
async def reindex_document(
    request: Request,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    document = await _service(db, user).reindex_document(
        document_id, actor_id=str(user.id), ip_address=get_client_ip(request)
    )
    return Envelope(
        code="OK",
        message="已重新投递解析与向量化任务",
        data=document,
        request_id=_request_id(request),
    )


@admin_knowledge_router.post("/reindex-all", response_model=Envelope[ReindexAllOut])
async def reindex_all(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    queued = await _service(db, user).reindex_all(
        actor_id=str(user.id), ip_address=get_client_ip(request)
    )
    return Envelope(
        code="OK",
        message="已批量重新投递索引任务",
        data=ReindexAllOut(queued=queued),
        request_id=_request_id(request),
    )


@admin_knowledge_router.delete(
    "/documents/{document_id}", response_model=Envelope[None]
)
async def delete_document(
    request: Request,
    document_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await _service(db, user).delete_document(
        document_id, actor_id=str(user.id), ip_address=get_client_ip(request)
    )
    return Envelope(
        code="OK",
        message="删除成功",
        data=None,
        request_id=_request_id(request),
    )