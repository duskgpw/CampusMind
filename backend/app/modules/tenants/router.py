"""租户公开接口（C-ROUTER-WIRING@1 追加行：变量 tenant_router，T11 首位装配）。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import Envelope
from app.core.config import settings
from app.core.database import get_db
from app.modules.tenants.schemas import TenantPublicConfig
from app.modules.tenants.service import TenantService

tenant_router = APIRouter(prefix="/api/v1/public", tags=["tenant"])


@tenant_router.get("/tenant", response_model=Envelope[TenantPublicConfig])
async def get_public_tenant(
    request: Request, db: AsyncSession = Depends(get_db)
) -> Envelope[TenantPublicConfig]:
    config = await TenantService(db).get_public_config(
        tenant_code=settings.DEFAULT_TENANT_CODE
    )
    return Envelope(data=config, request_id=getattr(request.state, "request_id", None))