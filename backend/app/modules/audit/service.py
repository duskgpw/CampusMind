"""审计服务（design.md C-SECURITY@1）：在调用方事务内写入 audit_logs，不自行 commit。"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, User


class AuditService:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def log(
        self,
        *,
        actor_id: uuid.UUID | str,
        action: str,
        target_type: str,
        target_id: str | None = None,
        detail: dict | None = None,
        ip_address: str | None = None,
    ) -> None:
        # audit_logs.tenant_id 为 NOT NULL，而契约 log 签名未含 tenant_id：
        # 按操作人归属租户在调用方同一事务内解析，不增加调用方负担
        actor_pk = actor_id if isinstance(actor_id, uuid.UUID) else uuid.UUID(actor_id)
        result = await self._session.execute(
            select(User.tenant_id).where(User.id == actor_pk)
        )
        tenant_id = result.scalar_one_or_none()
        if tenant_id is None:
            raise ValueError(f"审计操作人不存在：actor_id={actor_id}")

        self._session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_id=actor_pk,
                action=action,
                target_type=target_type,
                target_id=target_id,
                detail=detail or {},
                ip_address=ip_address,
            )
        )
        # 提交由调用方事务统一负责