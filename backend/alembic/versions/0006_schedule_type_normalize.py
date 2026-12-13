"""personal_schedules.schedule_type 存量归一为规范大写枚举（P1-06）

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-13

历史 seed 与早期写入使用 ``study_plan`` / ``exam_review`` / ``teaching`` 等小写取值，
而 PATCH /personal/schedules/{id} 的 Schema 只接受大写枚举，导致编辑既有日程恒 400。
本迁移按与 app.modules.personal.schedule_service.SCHEDULE_TYPE_ALIASES 一致的映射
幂等清洗存量行；已为规范值的行不会被再次更新。

降级不可逆：``STUDY`` 无法区分原值来自 ``study_plan`` 还是 ``exam_review``，
故 downgrade() 不做数据回写（不做任何猜测性还原）。
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "personal_schedules"
_ALIASES: dict[str, tuple[str, ...]] = {
    "STUDY": ("study", "study_plan", "exam_review", "review"),
    "TEACHING": ("teaching", "course"),
    "MEETING": ("meeting",),
    "REMINDER": ("reminder",),
    "OTHER": ("other",),
}


def upgrade() -> None:
    bind = op.get_bind()
    for canonical, aliases in _ALIASES.items():
        bind.execute(
            sa.text(
                f"UPDATE {_TABLE} SET schedule_type = :canonical "  # noqa: S608
                f"WHERE lower(schedule_type) IN :aliases AND schedule_type <> :canonical"
            ).bindparams(
                sa.bindparam("aliases", value=list(aliases), expanding=True),
                canonical=canonical,
            )
        )


def downgrade() -> None:
    """归一不可逆，遗留原值已无法区分，保持现状。"""