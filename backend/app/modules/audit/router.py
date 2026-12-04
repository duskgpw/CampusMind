"""审计日志查询端点（API_SPECIFICATION.md §7.4：GET /api/v1/admin/audit-logs）。

仅 ADMIN 可访问；detail 的脱敏由写入侧（各管理写操作调用 AuditService.log 时）保证。
"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user, require_roles
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import AuditLog, User
from app.modules.audit.schemas import AuditLogOut

router = APIRouter(prefix="/api/v1/admin/audit-logs", tags=["admin-audit"])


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
        select(AuditLog, User.display_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await session.execute(stmt)).all()
    out_items: list[AuditLogOut] = []
    for log_item, actor_name in rows:
        dto = AuditLogOut.model_validate(log_item)
        dto.actor_name = actor_name
        out_items.append(dto)
    data = PageData(
        items=out_items,
        total=int(total),
        page=page,
        page_size=page_size,
    )
    return Envelope(data=data, request_id=_request_id(request))