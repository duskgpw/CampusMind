"""审计日志查询端点（API_SPECIFICATION.md §7.4：GET /api/v1/admin/audit-logs）。

仅 ADMIN 可访问；detail 的脱敏由写入侧（各管理写操作调用 AuditService.log 时）保证。
"""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user, require_roles
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import AuditLog, User

router = APIRouter(prefix="/api/v1/admin/audit-logs", tags=["admin-audit"])


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_id: uuid.UUID
    action: str
    target_type: str
    target_id: str | None = None
    detail: dict
    ip_address: str | None = None
    created_at: datetime


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("", response_model=Envelope[PageData[AuditLogOut]])
async def list_audit_logs(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[PageData[AuditLogOut]]:
    conditions = [AuditLog.tenant_id == current_user.tenant_id]
    total = (
        await session.execute(
            select(func.count()).select_from(AuditLog).where(*conditions)
        )
    ).scalar_one()
    stmt = (
        select(AuditLog)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list((await session.execute(stmt)).scalars().all())
    data = PageData(
        items=[AuditLogOut.model_validate(item) for item in items],
        total=int(total),
        page=page,
        page_size=page_size,
    )
    return Envelope(data=data, request_id=_request_id(request))