"""管理端通知全量查询端点（API_SPECIFICATION.md §7.3）。

查看全校所有通知（含已下架 OFFLINE）；下架/恢复/编辑复用师生端
PATCH /api/v1/notices/{notice_id}（ADMIN 权限分支），不在此重复建模。
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user, require_roles
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import User
from app.modules.notices.schemas import NoticeOut
from app.modules.notices.service import NoticeService

admin_notices_router = APIRouter(prefix="/api/v1/admin/notices", tags=["admin-notices"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@admin_notices_router.get("", response_model=Envelope[PageData[NoticeOut]])
async def list_all_notices(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: Literal["PUBLISHED", "OFFLINE"] | None = Query(default=None),
    category: str | None = Query(default=None, max_length=64),
    keyword: str | None = Query(default=None, max_length=128),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[PageData[NoticeOut]]:
    svc = NoticeService(session, current_user.tenant_id)
    data = await svc.list_all(
        page=page,
        page_size=page_size,
        status=status,
        category=category,
        keyword=keyword,
    )
    return Envelope(data=data, request_id=_request_id(request))