"""guides 模块 ORM 模型（DATABASE_DESIGN.md §3.10 faqs / §3.11 service_guides）。"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Faq(Base):
    __tablename__ = "faqs"
    __table_args__ = (Index("idx_faqs_tenant_status_sort", "tenant_id", "status", "sort_order"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    category: Mapped[str] = mapped_column(
        String(64), nullable=False, default="常见问题", server_default="常见问题"
    )
    question: Mapped[str] = mapped_column(String(500), nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="PUBLISHED", server_default="PUBLISHED"
    )
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ServiceGuide(Base):
    __tablename__ = "service_guides"
    __table_args__ = (
        Index("idx_guides_tenant_status_cat", "tenant_id", "status", "category", "sort_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(
        String(64), nullable=False, default="教务办事", server_default="教务办事"
    )
    department: Mapped[str] = mapped_column(String(128), nullable=False)
    target_roles: Mapped[str] = mapped_column(
        String(64), nullable=False, default="全体师生", server_default="全体师生"
    )
    summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    process_content: Mapped[str] = mapped_column(Text, nullable=False)
    external_link: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="PUBLISHED", server_default="PUBLISHED"
    )
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )