"""FAQ 与办事指南师生端只读端点（API_SPECIFICATION.md §5.2）。

均要求已登录；仅返回 PUBLISHED 记录；FAQ 不分页（按 sort_order 升序），
指南分页返回；指南详情仅开放已发布版本（OFFLINE 一律 404）。
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import User
from app.modules.guides.schemas import FaqOut, GuideOut
from app.modules.guides.service import FaqService, GuideService

router = APIRouter(prefix="/api/v1", tags=["faqs", "guides"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("/faqs", response_model=Envelope[list[FaqOut]])
async def list_faqs(
    request: Request,
    category: str | None = Query(default=None, max_length=64),
    keyword: str | None = Query(default=None, max_length=128),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[list[FaqOut]]:
    svc = FaqService(session, current_user.tenant_id)
    data = await svc.list_published(category=category, keyword=keyword)
    return Envelope(data=data, request_id=_request_id(request))


@router.get("/guides", response_model=Envelope[PageData[GuideOut]])
async def list_guides(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    category: str | None = Query(default=None, max_length=64),
    keyword: str | None = Query(default=None, max_length=128),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[PageData[GuideOut]]:
    svc = GuideService(session, current_user.tenant_id)
    data = await svc.list_published(
        page=page, page_size=page_size, category=category, keyword=keyword
    )
    return Envelope(data=data, request_id=_request_id(request))


@router.get("/guides/{guide_id}", response_model=Envelope[GuideOut])
async def get_guide(
    request: Request,
    guide_id: UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[GuideOut]:
    svc = GuideService(session, current_user.tenant_id)
    data = await svc.get_published(guide_id)
    return Envelope(data=data, request_id=_request_id(request))