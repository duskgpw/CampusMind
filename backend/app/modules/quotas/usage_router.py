"""AI 调用流水与用量统计端点（API_SPECIFICATION.md §7.4；C-ROUTER-WIRING@1: admin_usage_router）。

流水表本身不含任何对话正文，可安全分页展示全部字段。
`GET /admin/ai-usage/stats` 见 C-API-USAGE-STATS@1，仅 ADMIN，只读不 commit。
"""

import uuid as uuid_module

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user, require_roles
from app.common.exceptions import BadRequestError
from app.core.database import get_db
from app.common.schemas import Envelope, PageData
from app.models import AiUsageLog, User
from app.modules.quotas.schemas import UsageLogOut, UsageStatsOut
from app.modules.quotas.usage_service import UsageStatsService

admin_usage_router = APIRouter(prefix="/api/v1/admin/ai-usage", tags=["admin-ai-usage"])


@admin_usage_router.get("/logs", response_model=Envelope[PageData[UsageLogOut]])
async def list_usage_logs(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None),
    usage_type: str | None = Query(default=None),
    model_name: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
    _guard: None = Depends(require_roles("ADMIN")),
) -> Envelope:
    conditions = [AiUsageLog.tenant_id == admin.tenant_id]
    if status:
        conditions.append(AiUsageLog.status == status)
    if usage_type:
        conditions.append(AiUsageLog.usage_type == usage_type)
    if model_name:
        conditions.append(AiUsageLog.model_name.ilike(f"%{model_name}%"))
    if user_id:
        try:
            conditions.append(AiUsageLog.user_id == uuid_module.UUID(user_id))
        except ValueError:
            raise BadRequestError("user_id 参数格式错误") from None

    total = (
        await session.execute(
            select(func.count()).select_from(AiUsageLog).where(*conditions)
        )
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(AiUsageLog)
                .where(*conditions)
                .order_by(AiUsageLog.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    data = PageData(
        items=[UsageLogOut.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )
    return Envelope(data=data, request_id=getattr(request.state, "request_id", None))


@admin_usage_router.get("/stats", response_model=Envelope[UsageStatsOut])
async def get_usage_stats(
    request: Request,
    days: int = Query(default=7, description="统计窗口天数，取值 1..90"),
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
    _guard: None = Depends(require_roles("ADMIN")),
) -> Envelope:
    # 手工校验而非 Query(ge/le)，以便越界返回 BAD_REQUEST（400）而非 VALIDATION_ERROR
    if not 1 <= days <= 90:
        raise BadRequestError("days 取值需在 1..90 之间")
    stats = await UsageStatsService(session).build_stats(
        tenant_id=admin.tenant_id, days=days
    )
    return Envelope(
        data=UsageStatsOut.model_validate(stats),
        request_id=getattr(request.state, "request_id", None),
    )