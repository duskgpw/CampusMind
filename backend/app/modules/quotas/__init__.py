"""配额模块（T8）。

公开面（design.md C-QUOTA-SVC@1）：QuotaService（分钟限流 + Asia/Shanghai 日配额）；
T10 消费 enforce_minute_rate / enforce_daily_quota / remaining_today / quota_summary。
"""

from app.modules.quotas.service import QuotaService

__all__ = ["QuotaService"]