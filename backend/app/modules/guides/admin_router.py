"""FAQ 与办事指南管理端端点（API_SPECIFICATION.md §7.3）。

全部端点强制 ADMIN（require_roles）；列表返回全部状态记录，
新增/编辑/上下架/删除的写操作均在事务内经 AuditService 写审计日志。
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user, require_roles
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import User
from app.modules.audit.service import AuditService
from app.modules.guides.schemas import (
    FaqCreate,
    FaqOut,
    FaqUpdate,
    GuideCreate,
    GuideOut,
    GuideUpdate,
)
from app.modules.guides.service import FaqService, GuideService

admin_guides_router = APIRouter(prefix="/api/v1/admin", tags=["admin-faqs", "admin-guides"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# ---------- FAQ 管理 ----------


@admin_guides_router.get("/faqs", response_model=Envelope[PageData[FaqOut]])
async def admin_list_faqs(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: Literal["PUBLISHED", "OFFLINE"] | None = Query(default=None),
    category: str | None = Query(default=None, max_length=64),
    keyword: str | None = Query(default=None, max_length=128),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[PageData[FaqOut]]:
    svc = FaqService(session, current_user.tenant_id)
    data = await svc.list_all(
        page=page, page_size=page_size, status=status, category=category, keyword=keyword
    )
    return Envelope(data=data, request_id=_request_id(request))


@admin_guides_router.post("/faqs", response_model=Envelope[FaqOut], status_code=201)
async def admin_create_faq(
    payload: FaqCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[FaqOut]:
    svc = FaqService(session, current_user.tenant_id, AuditService(session))
    data = await svc.create(actor=current_user, data=payload, ip_address=_client_ip(request))
    return Envelope(message="FAQ 创建成功", data=data, request_id=_request_id(request))


@admin_guides_router.patch("/faqs/{faq_id}", response_model=Envelope[FaqOut])
async def admin_update_faq(
    faq_id: UUID,
    payload: FaqUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[FaqOut]:
    svc = FaqService(session, current_user.tenant_id, AuditService(session))
    data = await svc.update(
        faq_id=faq_id, actor=current_user, data=payload, ip_address=_client_ip(request)
    )
    return Envelope(message="FAQ 更新成功", data=data, request_id=_request_id(request))


@admin_guides_router.delete("/faqs/{faq_id}")
async def admin_delete_faq(
    faq_id: UUID,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope:
    svc = FaqService(session, current_user.tenant_id, AuditService(session))
    await svc.delete(faq_id=faq_id, actor=current_user, ip_address=_client_ip(request))
    return Envelope(message="FAQ 删除成功", request_id=_request_id(request))


# ---------- 办事指南管理 ----------


@admin_guides_router.get("/guides", response_model=Envelope[PageData[GuideOut]])
async def admin_list_guides(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: Literal["PUBLISHED", "OFFLINE"] | None = Query(default=None),
    category: str | None = Query(default=None, max_length=64),
    keyword: str | None = Query(default=None, max_length=128),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[PageData[GuideOut]]:
    svc = GuideService(session, current_user.tenant_id)
    data = await svc.list_all(
        page=page, page_size=page_size, status=status, category=category, keyword=keyword
    )
    return Envelope(data=data, request_id=_request_id(request))


@admin_guides_router.post("/guides", response_model=Envelope[GuideOut], status_code=201)
async def admin_create_guide(
    payload: GuideCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[GuideOut]:
    svc = GuideService(session, current_user.tenant_id, AuditService(session))
    data = await svc.create(actor=current_user, data=payload, ip_address=_client_ip(request))
    return Envelope(message="办事指南创建成功", data=data, request_id=_request_id(request))


@admin_guides_router.patch("/guides/{guide_id}", response_model=Envelope[GuideOut])
async def admin_update_guide(
    guide_id: UUID,
    payload: GuideUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[GuideOut]:
    svc = GuideService(session, current_user.tenant_id, AuditService(session))
    data = await svc.update(
        guide_id=guide_id, actor=current_user, data=payload, ip_address=_client_ip(request)
    )
    return Envelope(message="办事指南更新成功", data=data, request_id=_request_id(request))


@admin_guides_router.delete("/guides/{guide_id}")
async def admin_delete_guide(
    guide_id: UUID,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope:
    svc = GuideService(session, current_user.tenant_id, AuditService(session))
    await svc.delete(guide_id=guide_id, actor=current_user, ip_address=_client_ip(request))
    return Envelope(message="办事指南删除成功", request_id=_request_id(request))