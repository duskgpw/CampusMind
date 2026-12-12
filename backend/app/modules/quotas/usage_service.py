"""AI 用量统计聚合（design.md C-API-USAGE-STATS@1）。

口径：
- 租户内 `ai_usage_logs` 取 `created_at >= now - days` 窗口，只读、不 commit；
- `cost_cents = round(sum(estimated_cost) * 100)`：先以 Decimal 求和再换算，
  避免浮点累加误差；round 采用 Python/Decimal 默认的 ROUND_HALF_EVEN；
- `by_day` 按 `usage_date`（Asia/Shanghai 自然日）分组升序，缺失日不补零；
- `by_model` 按 requests 降序（同值按 model_name 升序），`by_usage_type` 同理；
- 失败请求计入 requests 与 estimated_cost（有失败成本的场景），token 仍按实际值累加。
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AiUsageLog

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def cost_cents(value: Decimal | int | None) -> int:
    """Numeric(12,6) 元金额 → 整数分（四舍六入五成双，与 `round` 语义一致）。"""
    total = value if isinstance(value, Decimal) else Decimal(str(value or 0))
    return int(round(total * 100))


def _bucket_columns() -> tuple:
    return (
        func.count(AiUsageLog.id).label("requests"),
        func.coalesce(
            func.sum(case((AiUsageLog.status == "SUCCESS", 1), else_=0)), 0
        ).label("success"),
        func.coalesce(
            func.sum(case((AiUsageLog.status == "FAILED", 1), else_=0)), 0
        ).label("failed"),
        func.coalesce(func.sum(AiUsageLog.prompt_tokens), 0).label("prompt_tokens"),
        func.coalesce(func.sum(AiUsageLog.completion_tokens), 0).label("completion_tokens"),
        func.coalesce(func.sum(AiUsageLog.estimated_cost), 0).label("estimated_cost"),
    )


def _bucket(row) -> dict:
    return {
        "requests": int(row.requests),
        "success": int(row.success),
        "failed": int(row.failed),
        "prompt_tokens": int(row.prompt_tokens),
        "completion_tokens": int(row.completion_tokens),
        "cost_cents": cost_cents(row.estimated_cost),
    }


class UsageStatsService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def build_stats(
        self, *, tenant_id, days: int, now: datetime | None = None
    ) -> dict:
        now_shanghai = (now or datetime.now(SHANGHAI_TZ)).astimezone(SHANGHAI_TZ)
        cutoff = now_shanghai - timedelta(days=days)
        window = (
            AiUsageLog.tenant_id == tenant_id,
            AiUsageLog.created_at >= cutoff,
        )

        totals_row = (
            await self._session.execute(select(*_bucket_columns()).where(*window))
        ).one()

        by_model_rows = (
            await self._session.execute(
                select(AiUsageLog.model_name, *_bucket_columns())
                .where(*window)
                .group_by(AiUsageLog.model_name)
                .order_by(
                    func.count(AiUsageLog.id).desc(), AiUsageLog.model_name.asc()
                )
            )
        ).all()

        by_day_rows = (
            await self._session.execute(
                select(AiUsageLog.usage_date, *_bucket_columns())
                .where(*window)
                .group_by(AiUsageLog.usage_date)
                .order_by(AiUsageLog.usage_date.asc())
            )
        ).all()

        by_type_rows = (
            await self._session.execute(
                select(AiUsageLog.usage_type, *_bucket_columns())
                .where(*window)
                .group_by(AiUsageLog.usage_type)
                .order_by(
                    func.count(AiUsageLog.id).desc(), AiUsageLog.usage_type.asc()
                )
            )
        ).all()

        end: date = now_shanghai.date()
        return {
            "range": {"start": cutoff.date(), "end": end, "days": days},
            "totals": _bucket(totals_row),
            "by_model": [
                {"model_name": row.model_name, **_bucket(row)} for row in by_model_rows
            ],
            "by_day": [
                {"usage_date": row.usage_date, **_bucket(row)} for row in by_day_rows
            ],
            "by_usage_type": [
                {"usage_type": row.usage_type, **_bucket(row)} for row in by_type_rows
            ],
        }