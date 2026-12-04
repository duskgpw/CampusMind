"""租户服务层：公开配置查询（零硬编码，文案一律来自 tenants 表，ADR-008）。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import NotFoundError
from app.modules.tenants.models import Tenant
from app.modules.tenants.schemas import TenantPublicConfig


class TenantService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_public_config(self, *, tenant_code: str) -> TenantPublicConfig:
        tenant = (
            await self.session.execute(select(Tenant).where(Tenant.code == tenant_code))
        ).scalar_one_or_none()
        if tenant is None or not tenant.is_active:
            raise NotFoundError("租户配置不存在，请先执行 python -m app.cli init-system")
        return TenantPublicConfig(
            name=tenant.name,
            welcome_title=tenant.welcome_title,
            welcome_message=tenant.welcome_message,
            suggested_questions=tenant.suggested_questions or [],
            ticket_disclaimer=tenant.ticket_disclaimer,
        )