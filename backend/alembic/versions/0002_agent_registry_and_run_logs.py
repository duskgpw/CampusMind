"""agent system: agent_registry + agent_run_logs (18 tables total)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04

表结构 100% 对齐 01_数据库设计.md §3.17 / §3.18。
种子数据由 `python -m app.cli init-system` 写入，不在迁移中插入。
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ---- 3.17 agent_registry ----
    op.create_table(
        "agent_registry",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("agent_key", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("duty_prompt", sa.Text(), nullable=False),
        sa.Column("supported_intents", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("tool_whitelist", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("model_type", sa.String(length=32), nullable=False, server_default="CHAT"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_agent_registry_tenant_key", "agent_registry", ["tenant_id", "agent_key"], unique=True
    )
    op.create_index("idx_agent_registry_enabled", "agent_registry", ["tenant_id", "enabled"])

    # ---- 3.18 agent_run_logs ----
    op.create_table(
        "agent_run_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("route_decision", sa.String(length=64), nullable=False),
        sa.Column("agents_involved", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("execution_mode", sa.String(length=16), nullable=False, server_default="SINGLE"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("result_summary", sa.Text(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["message_id"], ["messages.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_agent_run_logs_tenant_created",
        "agent_run_logs",
        ["tenant_id", sa.text("created_at DESC")],
    )
    op.create_index("idx_agent_run_logs_task", "agent_run_logs", ["task_id"])
    op.create_index("idx_agent_run_logs_status", "agent_run_logs", ["tenant_id", "status"])


def downgrade() -> None:
    op.drop_index("idx_agent_run_logs_status", table_name="agent_run_logs")
    op.drop_index("idx_agent_run_logs_task", table_name="agent_run_logs")
    op.drop_index("idx_agent_run_logs_tenant_created", table_name="agent_run_logs")
    op.drop_table("agent_run_logs")

    op.drop_index("idx_agent_registry_enabled", table_name="agent_registry")
    op.drop_index("uq_agent_registry_tenant_key", table_name="agent_registry")
    op.drop_table("agent_registry")