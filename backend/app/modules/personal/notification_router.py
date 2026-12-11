"""个人通知读取端点（V1.1_API_DESIGN.md §三.5，C-NOTIFY-READ@1）。

四个端点均为登录用户自读：可见范围严格由收件明细行决定，无管理员代读接口；
main.py 的 include 由 T9 装配，本模块只导出 router。
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import User
from app.modules.personal.notification_schemas import (
    NotificationOut,
    NotificationReadAllResult,
)
from app.modules.personal.notification_service import NotificationService

router = APIRouter(
    prefix="/api/v1/personal/notifications", tags=["personal-notifications"]
)


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("", response_model=Envelope[PageData[NotificationOut]])
async def list_notifications(
    request: Request,
    unread_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[PageData[NotificationOut]]:
    svc = NotificationService(session)
    data = await svc.list_notifications(
        user_id=current_user.id,
        page=page,
        page_size=page_size,
        unread_only=unread_only,
    )
    return Envelope(data=data, request_id=_request_id(request))


@router.get("/{notification_id}", response_model=Envelope[NotificationOut])
async def get_notification(
    notification_id: UUID,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[NotificationOut]:
    svc = NotificationService(session)
    data = await svc.get_notification(
        user_id=current_user.id, notification_id=notification_id
    )
    return Envelope(data=data, request_id=_request_id(request))


@router.post("/read-all", response_model=Envelope[NotificationReadAllResult])
async def mark_all_read(
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[NotificationReadAllResult]:
    svc = NotificationService(session)
    updated_count = await svc.mark_all_read(user_id=current_user.id)
    return Envelope(
        message="全部通知已标记为已读",
        data=NotificationReadAllResult(updated_count=updated_count),
        request_id=_request_id(request),
    )


@router.post("/{notification_id}/read", response_model=Envelope[NotificationOut])
async def mark_read(
    notification_id: UUID,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[NotificationOut]:
    svc = NotificationService(session)
    data = await svc.mark_read(user_id=current_user.id, notification_id=notification_id)
    return Envelope(
        message="通知已标记为已读", data=data, request_id=_request_id(request)
    )