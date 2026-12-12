"""管理端演示环境重置端点（design.md C-DEMO-RESET@1，REQ-DEMO-01）。

- ``POST /api/v1/admin/demo-env/reset``：仅 ADMIN；body 可选 ``{"force": true}``，
  ``force`` 只允许 true（false/None → 422）；内部以 ``force=True`` 调用
  ``seed_v11_demo``——先清演示行（``is_mock_data=true`` 与演示邮箱）再重建，
  因此重复调用 counts 不变、行数不翻倍。
正常响应由端点返回 Envelope（main.py 无自动包装中间件），错误路径只 raise AppError。
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Body, Depends, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_client_ip, require_roles
from app.common.schemas import Envelope
from app.core.database import get_db
from app.models import User
from app.modules.campus_sim.seed_data import seed_v11_demo

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/admin", tags=["admin-demo"])
# T6（装配）按契约名 include
demo_router = router

TZ_SHANGHAI = timezone(timedelta(hours=8))


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


class DemoResetRequest(BaseModel):
    """重置请求体：``force`` 语义上恒为 true，显式传 false/None 直接 422。"""

    force: Literal[True] = True


class DemoResetOut(BaseModel):
    counts: dict[str, int]
    reset_at: str


@router.post("/demo-env/reset", response_model=Envelope[DemoResetOut])
async def reset_demo_env(
    request: Request,
    payload: DemoResetRequest | None = Body(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("ADMIN")),
) -> Envelope[DemoResetOut]:
    # force 只允许 true；省略请求体等价于 {"force": true}
    _ = payload
    counts = await seed_v11_demo(db, tenant_id=current_user.tenant_id, force=True)
    reset_at = datetime.now(TZ_SHANGHAI).isoformat(timespec="seconds")
    logger.info(
        "demo env reset by admin=%s ip=%s counts=%s",
        current_user.id,
        get_client_ip(request),
        counts,
    )
    return Envelope(
        message="演示环境已重置",
        data=DemoResetOut(counts=counts, reset_at=reset_at),
        request_id=_request_id(request),
    )