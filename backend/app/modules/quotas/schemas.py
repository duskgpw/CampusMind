"""配额与用量 Schema（API_SPECIFICATION.md §4.1 / §7.4）。"""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class QuotaSummaryOut(BaseModel):
    role: str
    daily_limit: int | None = None      # None = 不限（ADMIN）
    used_today: int
    remaining_today: int | None = None  # None = 不限（ADMIN）
    is_unlimited: bool
    reset_at: str                       # 次日 00:00+08:00 的 ISO 字符串


class QuotaPolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    role: str
    daily_request_limit: int
    rate_limit_per_minute: int
    max_input_chars: int
    updated_at: datetime


class QuotaPolicyUpsertItem(BaseModel):
    # ADMIN 默认无限额，不提供策略配置
    role: Literal["STUDENT", "TEACHER"]
    daily_request_limit: int = Field(ge=0)
    rate_limit_per_minute: int = Field(ge=1)
    max_input_chars: int = Field(ge=1)


class QuotaPolicyBatchUpdate(BaseModel):
    policies: list[QuotaPolicyUpsertItem] = Field(min_length=1)


class UsageLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID | None = None
    conversation_id: UUID | None = None
    usage_date: date
    usage_type: str
    provider: str
    model_name: str
    is_fallback: bool
    status: str
    error_code: str | None = None
    error_detail: str | None = None
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimated_cost: float
    created_at: datetime


# ---------- C-API-USAGE-STATS@1 ----------


class UsageStatsBucketOut(BaseModel):
    requests: int = 0
    success: int = 0
    failed: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_cents: int = 0


class UsageByModelOut(UsageStatsBucketOut):
    model_name: str


class UsageByDayOut(UsageStatsBucketOut):
    usage_date: date


class UsageByUsageTypeOut(UsageStatsBucketOut):
    usage_type: str


class UsageStatsRangeOut(BaseModel):
    start: date
    end: date
    days: int


class UsageStatsOut(BaseModel):
    range: UsageStatsRangeOut
    totals: UsageStatsBucketOut
    by_model: list[UsageByModelOut] = Field(default_factory=list)
    by_day: list[UsageByDayOut] = Field(default_factory=list)
    by_usage_type: list[UsageByUsageTypeOut] = Field(default_factory=list)