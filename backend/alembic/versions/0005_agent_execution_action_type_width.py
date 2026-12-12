"""agent_execution_records.action_type 扩宽 VARCHAR(20) → VARCHAR(64)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-12

V1.0 的 action_type 为 VARCHAR(20)，V1.1 动作名（如 business.create_repair_order）
超出该宽度会被截断。本迁移仅扩宽该列；downgrade() 反向缩回 20，若库中已存在
超长值则显式抛错而非静默截断。

契约：C-MIGRATION-0005@1（design.md §2.2）
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "agent_execution_records"
_COLUMN = "action_type"
_WIDE_LENGTH = 64
_NARROW_LENGTH = 20


def upgrade() -> None:
    op.alter_column(
        _TABLE,
        _COLUMN,
        existing_type=sa.String(length=_NARROW_LENGTH),
        type_=sa.String(length=_WIDE_LENGTH),
        existing_nullable=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    max_length = bind.execute(
        sa.text(f"SELECT COALESCE(max(length({_COLUMN})), 0) FROM {_TABLE}")  # noqa: S608
    ).scalar_one()
    if max_length > _NARROW_LENGTH:
        raise RuntimeError(
            f"无法回退 {_TABLE}.{_COLUMN} 至 VARCHAR({_NARROW_LENGTH})："
            f"存在长度 {max_length} 的动作名，请先清理超长值再重试"
        )

    op.alter_column(
        _TABLE,
        _COLUMN,
        existing_type=sa.String(length=_WIDE_LENGTH),
        type_=sa.String(length=_NARROW_LENGTH),
        existing_nullable=False,
    )