"""配额策略管理端点（API_SPECIFICATION.md §7.4；C-ROUTER-WIRING@1: admin_quota_router）。

PUT 成功（事务提交）后删除 Redis 策略缓存键立即生效；删除失败仅记日志，
等待 60s 兜底 TTL 自愈（服务交互矩阵 #9）。
"""

import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user, require_roles
from app.common.schemas import Envelope
from app.core.database import get_db
from app.core.redis import get_redis
from app.models import User
from app.modules.quotas.schemas import QuotaPolicyBatchUpdate, QuotaPolicyOut
from app.modules.quotas.service import QuotaPolicyService, policy_cache_key

logger = logging.getLogger("app.quotas.admin")

admin_quota_router = APIRouter(prefix="/api/v1/admin/quota-policies", tags=["admin-quota-policies"])


@admin_quota_router.get("", response_model=Envelope[list[QuotaPolicyOut]])
async def list_quota_policies(
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
    _guard: None = Depends(require_roles("ADMIN")),
) -> Envelope:
    service = QuotaPolicyService(session)
    rows = await service.list_policies(admin.tenant_id)
    return Envelope(
        data=[QuotaPolicyOut.model_validate(row) for row in rows],
        request_id=getattr(request.state, "request_id", None),
    )


@admin_quota_router.put("", response_model=Envelope[list[QuotaPolicyOut]])
async def update_quota_policies(
    payload: QuotaPolicyBatchUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
    _guard: None = Depends(require_roles("ADMIN")),
) -> Envelope:
    service = QuotaPolicyService(session)
    rows = await service.upsert_policies(
        tenant_id=admin.tenant_id, actor=admin, items=payload.policies
    )
    await session.commit()
    for row in rows:
        await session.refresh(row)
    try:
        await get_redis().delete(policy_cache_key(admin.tenant_id))
    except Exception:
        logger.warning("删除 quota_policies 缓存失败，等待 TTL 自愈", exc_info=True)
    return Envelope(
        data=[QuotaPolicyOut.model_validate(row) for row in rows],
        request_id=getattr(request.state, "request_id", None),
    )