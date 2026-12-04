"""quotas 模块 ORM 模型（DATABASE_DESIGN.md §3.14）。"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class QuotaPolicy(Base):
    """ADMIN 角色不建策略（默认无限额）。"""

    __tablename__ = "quota_policies"
    __table_args__ = (Index("uq_quota_policies_tenant_role", "tenant_id", "role", unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # STUDENT | TEACHER
    daily_request_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    rate_limit_per_minute: Mapped[int] = mapped_column(
        Integer, nullable=False, default=6, server_default="6"
    )
    max_input_chars: Mapped[int] = mapped_column(
        Integer, nullable=False, default=2000, server_default="2000"
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )