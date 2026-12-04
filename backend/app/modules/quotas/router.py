"""师生端配额查询端点（API_SPECIFICATION.md §4.1；C-ROUTER-WIRING@1: quotas_router）。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user
from app.common.schemas import Envelope
from app.core.database import get_db
from app.core.redis import get_redis
from app.models import User
from app.modules.quotas.schemas import QuotaSummaryOut
from app.modules.quotas.service import QuotaService

quotas_router = APIRouter(prefix="/api/v1/quotas", tags=["quotas"])


@quotas_router.get("/me", response_model=Envelope[QuotaSummaryOut])
async def get_my_quota(
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope:
    service = QuotaService(session, get_redis(), current_user.tenant_id)
    summary = await service.quota_summary(user=current_user)
    return Envelope(
        data=QuotaSummaryOut(**summary),
        request_id=getattr(request.state, "request_id", None),
    )