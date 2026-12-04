"""校园通知师生端端点（API_SPECIFICATION.md §5.1）。

- 列表/详情：已登录，仅返回 PUBLISHED 且未过期通知，置顶优先；
- 发布：TEACHER / ADMIN；编辑与删除：发布者本人 / ADMIN（细分校验在 service 内，
  教师触碰上下架/置顶管控字段返回 400，非本人操作返回 403）；
- 管理员对通知的编辑/置顶/下架/恢复/删除在事务内写审计日志。
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_client_ip, get_current_user, require_roles
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import User
from app.modules.audit.service import AuditService
from app.modules.notices.schemas import NoticeCreate, NoticeOut, NoticeUpdate
from app.modules.notices.service import NoticeService

router = APIRouter(prefix="/api/v1/notices", tags=["notices"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)



@router.get("", response_model=Envelope[PageData[NoticeOut]])
async def list_notices(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    category: str | None = Query(default=None, max_length=64),
    keyword: str | None = Query(default=None, max_length=128),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[PageData[NoticeOut]]:
    svc = NoticeService(session, current_user.tenant_id)
    data = await svc.list_published(
        page=page, page_size=page_size, category=category, keyword=keyword
    )
    return Envelope(data=data, request_id=_request_id(request))


@router.get("/{notice_id}", response_model=Envelope[NoticeOut])
async def get_notice(
    request: Request,
    notice_id: UUID,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[NoticeOut]:
    svc = NoticeService(session, current_user.tenant_id)
    data = await svc.get_published(notice_id)
    return Envelope(data=data, request_id=_request_id(request))


@router.post("", response_model=Envelope[NoticeOut], status_code=201)
async def create_notice(
    payload: NoticeCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _publisher_guard: object = Depends(require_roles("TEACHER", "ADMIN")),
) -> Envelope[NoticeOut]:
    svc = NoticeService(session, current_user.tenant_id, AuditService(session))
    data = await svc.create(
        actor=current_user, data=payload, ip_address=get_client_ip(request)
    )
    return Envelope(
        message="通知发布成功", data=data, request_id=_request_id(request)
    )


@router.patch("/{notice_id}", response_model=Envelope[NoticeOut])
async def update_notice(
    notice_id: UUID,
    payload: NoticeUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _publisher_guard: object = Depends(require_roles("TEACHER", "ADMIN")),
) -> Envelope[NoticeOut]:
    # 管理员的编辑/置顶/下架/恢复在事务内写审计；教师编辑本人通知不写审计
    svc = NoticeService(session, current_user.tenant_id, AuditService(session))
    data = await svc.update(
        notice_id=notice_id,
        actor=current_user,
        data=payload,
        ip_address=get_client_ip(request),
    )
    return Envelope(
        message="通知更新成功", data=data, request_id=_request_id(request)
    )


@router.delete("/{notice_id}", response_model=Envelope)
async def delete_notice(
    notice_id: UUID,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _publisher_guard: object = Depends(require_roles("TEACHER", "ADMIN")),
) -> Envelope:
    svc = NoticeService(session, current_user.tenant_id, AuditService(session))
    await svc.delete(
        notice_id=notice_id, actor=current_user, ip_address=get_client_ip(request)
    )
    return Envelope(message="通知删除成功", request_id=_request_id(request))