"""管理端个人域契约端点（design.md C-ADMIN-CONTRACT@1，G-10/G-17）。

- ``PATCH /api/v1/admin/personal-profiles/{user_id}``：管理员维护关键档案字段；
  用户或档案不存在 → 404 且不隐式建档，白名单外字段与不存在班级 → 422。
- ``POST /api/v1/admin/personal-tasks/reconcile``：超时 ``running`` 任务对账，
  复用 ARQ 同一函数 ``reap_stale_personal_tasks``（条件更新，重复调用幂等）。
正常响应由端点返回 Envelope（main.py 无自动包装中间件），错误路径只 raise AppError。
"""

import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_client_ip, get_current_user, require_roles
from app.common.schemas import Envelope
from app.core.database import get_db
from app.models import User
from app.modules.personal.profile_service import ProfileService
from app.modules.personal.schemas import ProfileOut
from app.modules.personal.task_service import (
    STALE_TASK_THRESHOLD_SECONDS,
    reap_stale_personal_tasks,
)

router = APIRouter(prefix="/api/v1/admin", tags=["admin-personal"])
# T6（装配）按契约名 include；与 profile/task 路由的命名口径一致
admin_personal_router = router

RECONCILE_THRESHOLD_MIN = 1
RECONCILE_THRESHOLD_MAX = 86400


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _profile_service(db: AsyncSession, user: User) -> ProfileService:
    return ProfileService(db, user)


class ReconcileRequest(BaseModel):
    """对账阈值（秒）：默认 300，允许 1..86400。"""

    threshold_seconds: int = Field(
        default=STALE_TASK_THRESHOLD_SECONDS,
        ge=RECONCILE_THRESHOLD_MIN,
        le=RECONCILE_THRESHOLD_MAX,
    )


class ReconcileOut(BaseModel):
    reaped: int
    threshold_seconds: int


@router.patch("/personal-profiles/{user_id}", response_model=Envelope[ProfileOut])
async def admin_update_personal_profile(
    request: Request,
    user_id: uuid.UUID,
    payload: dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[ProfileOut]:
    """关键字段白名单写入；404 = 用户/档案不存在，422 = 字段不合法或班级不存在。"""
    data = await _profile_service(db, current_user).admin_update_profile(
        user_id, payload, ip_address=get_client_ip(request)
    )
    return Envelope(message="档案已更新", data=data, request_id=_request_id(request))


@router.post("/personal-tasks/reconcile", response_model=Envelope[ReconcileOut])
async def reconcile_personal_tasks(
    request: Request,
    payload: ReconcileRequest | None = Body(default=None),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[ReconcileOut]:
    """超时 running → failed（独立短事务）；同一阈值重复调用 reaped=0 即幂等。"""
    threshold = payload.threshold_seconds if payload is not None else STALE_TASK_THRESHOLD_SECONDS
    result = await reap_stale_personal_tasks(threshold_seconds=threshold, session=None)
    return Envelope(
        message="对账完成",
        data=ReconcileOut(**result),
        request_id=_request_id(request),
    )