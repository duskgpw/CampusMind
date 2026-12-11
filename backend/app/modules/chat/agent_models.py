"""Agent 注册与执行轨迹 ORM 模型（01_数据库设计.md §3.17 / §3.18）。

与 chat/models.py 分离，避免会话主流程模型与 Agent 调度日志相互耦合。
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AgentRegistry(Base):
    __tablename__ = "agent_registry"
    __table_args__ = (
        Index("uq_agent_registry_tenant_key", "tenant_id", "agent_key", unique=True),
        Index("idx_agent_registry_enabled", "tenant_id", "enabled"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    agent_key: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    duty_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    supported_intents: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    tool_whitelist: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    model_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="CHAT", server_default="CHAT"
    )
    allowed_roles: Mapped[list] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[\"STUDENT\", \"TEACHER\", \"ADMIN\"]'::jsonb"),
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class AgentRunLog(Base):
    """执行轨迹仅保留摘要，禁止记录对话正文全文（§3.18 写入时机）。"""

    __tablename__ = "agent_run_logs"
    __table_args__ = (
        Index("idx_agent_run_logs_tenant_created", "tenant_id", text("created_at DESC")),
        Index("idx_agent_run_logs_task", "task_id"),
        Index("idx_agent_run_logs_status", "tenant_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    task_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    personal_task_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("personal_tasks.id", ondelete="SET NULL"), nullable=True
    )
    route_decision: Mapped[str] = mapped_column(String(64), nullable=False)
    agents_involved: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    execution_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="SINGLE", server_default="SINGLE"
    )
    duration_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )