"""配额服务（design.md C-QUOTA-SVC@1）与管理端策略维护（API_SPECIFICATION.md §7.4）。

QuotaService：
- 分钟限流键 rl:{user_id}:60s，阈值取 quota_policies.rate_limit_per_minute，ADMIN 豁免；
- 日配额计数口径：ai_usage_logs WHERE user_id AND usage_date=Asia/Shanghai 当日 AND
  usage_type='CHAT' AND status='SUCCESS'，ADMIN 豁免，超额抛 QuotaExceededError；
- 角色无策略记录时按 daily_request_limit=0 拦截并提示管理员配置；
- 策略读取缓存键 quota_policies:{tenant_id}（JSON，兜底 TTL 60s）：
  PUT /admin/quota-policies 成功后由 admin_router 删键立即生效，删键失败时到期自愈。

QuotaPolicyService 为管理端 upsert（写 + AuditService.log 同一调用方事务，不 commit）。
"""

import json
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import QuotaExceededError
from app.common.rate_limit import enforce_rate_limit
from app.models import AiUsageLog, QuotaPolicy, User
from app.modules.audit.service import AuditService

logger = logging.getLogger("app.quotas")

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
POLICY_CACHE_TTL_SECONDS = 60
# 角色无策略记录（含 ADMIN）时的对话输入长度兜底上限，与 0001 迁移的列默认值一致
DEFAULT_MAX_INPUT_CHARS = 2000


def policy_cache_key(tenant_id: str) -> str:
    return f"quota_policies:{tenant_id}"


class QuotaService:
    def __init__(self, session: AsyncSession, redis: Redis, tenant_id: str) -> None:
        self._session = session
        self._redis = redis
        self._tenant_id = tenant_id

    async def enforce_minute_rate(self, *, user: User) -> None:
        if user.role == "ADMIN":
            return
        policy = await self._role_policy(user.role)
        if policy is None:
            # 角色无策略记录：分钟限流放行，由 enforce_daily_quota 按 0 拦截并提示配置
            return
        await enforce_rate_limit(self._redis, f"rl:{user.id}:60s", policy["rate_limit_per_minute"])

    async def enforce_daily_quota(self, *, user: User) -> None:
        if user.role == "ADMIN":
            return
        policy = await self._role_policy(user.role)
        limit = policy["daily_request_limit"] if policy else 0
        if limit <= 0:
            raise QuotaExceededError("管理员尚未为该角色配置可用的每日 AI 额度，请联系管理员")
        used = await self._used_today(user.id)
        if used >= limit:
            raise QuotaExceededError(f"今日 AI 额度已用尽（上限 {limit} 次），将于次日 00:00 重置")

    async def remaining_today(self, *, user: User) -> int | None:
        if user.role == "ADMIN":
            return None
        policy = await self._role_policy(user.role)
        limit = policy["daily_request_limit"] if policy else 0
        if limit <= 0:
            return 0
        used = await self._used_today(user.id)
        return max(0, limit - used)

    async def quota_summary(self, *, user: User) -> dict:
        now = datetime.now(SHANGHAI_TZ)
        reset_at = datetime.combine(
            now.date() + timedelta(days=1), datetime.min.time(), tzinfo=SHANGHAI_TZ
        ).isoformat()
        used = await self._used_today(user.id)
        if user.role == "ADMIN":
            return {
                "role": user.role,
                "daily_limit": None,
                "used_today": used,
                "remaining_today": None,
                "is_unlimited": True,
                "reset_at": reset_at,
            }
        policy = await self._role_policy(user.role)
        limit = policy["daily_request_limit"] if policy else 0
        return {
            "role": user.role,
            "daily_limit": limit,
            "used_today": used,
            "remaining_today": 0 if limit <= 0 else max(0, limit - used),
            "is_unlimited": False,
            "reset_at": reset_at,
        }

    async def get_role_policy(self, role: str) -> dict | None:
        """按角色读取有效策略（含 max_input_chars），供会话输入长度校验等场景使用。"""
        return await self._role_policy(role)

    async def get_max_input_chars(self, role: str) -> int:
        """角色输入长度上限：取 quota_policies.max_input_chars，缺失/非正时回退 2000。"""
        policy = await self.get_role_policy(role)
        if policy:
            limit = policy.get("max_input_chars")
            if isinstance(limit, int) and limit > 0:
                return limit
        return DEFAULT_MAX_INPUT_CHARS

    # ---------- 内部 ----------

    async def _used_today(self, user_id) -> int:
        today = datetime.now(SHANGHAI_TZ).date()
        total = await self._session.execute(
            select(func.count())
            .select_from(AiUsageLog)
            .where(
                AiUsageLog.user_id == user_id,
                AiUsageLog.usage_date == today,
                AiUsageLog.usage_type == "CHAT",
                # P1-02：成功计 1 次；客户端断连（CLIENT_ABORTED）已产生实际输出时同样计 1 次，
                # 防止"读半截就断"白嫖；上游 5xx/首包超时等未产出正文的 FAILED 仍免扣
                or_(
                    AiUsageLog.status == "SUCCESS",
                    and_(
                        AiUsageLog.status == "FAILED",
                        AiUsageLog.error_code == "CLIENT_ABORTED",
                        AiUsageLog.completion_tokens > 0,
                    ),
                ),
            )
        )
        return int(total.scalar_one())

    async def _role_policy(self, role: str) -> dict | None:
        return (await self._load_policies()).get(role)

    async def _load_policies(self) -> dict[str, dict]:
        cache_key = policy_cache_key(self._tenant_id)
        raw = None
        try:
            raw = await self._redis.get(cache_key)
        except Exception:
            logger.warning("读取 quota_policies 缓存失败，降级直查数据库", exc_info=True)
        if raw:
            try:
                return json.loads(raw)
            except (TypeError, ValueError):
                logger.warning("quota_policies 缓存内容损坏，重新加载")
        rows = (
            (
                await self._session.execute(
                    select(QuotaPolicy).where(QuotaPolicy.tenant_id == self._tenant_id)
                )
            )
            .scalars()
            .all()
        )
        policies = {
            row.role: {
                "daily_request_limit": row.daily_request_limit,
                "rate_limit_per_minute": row.rate_limit_per_minute,
                "max_input_chars": row.max_input_chars,
            }
            for row in rows
        }
        try:
            await self._redis.set(
                cache_key, json.dumps(policies), ex=POLICY_CACHE_TTL_SECONDS
            )
        except Exception:
            logger.warning("写入 quota_policies 缓存失败（不影响本次请求）", exc_info=True)
        return policies


class QuotaPolicyService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_policies(self, tenant_id: str) -> list[QuotaPolicy]:
        rows = await self._session.execute(
            select(QuotaPolicy)
            .where(QuotaPolicy.tenant_id == tenant_id)
            .order_by(QuotaPolicy.role)
        )
        return list(rows.scalars().all())

    async def upsert_policies(
        self, *, tenant_id: str, actor: User, items: list
    ) -> list[QuotaPolicy]:
        existing = {row.role: row for row in await self.list_policies(tenant_id)}
        result: list[QuotaPolicy] = []
        for item in items:
            row = existing.get(item.role)
            if row is None:
                row = QuotaPolicy(
                    tenant_id=tenant_id,
                    role=item.role,
                    daily_request_limit=item.daily_request_limit,
                    rate_limit_per_minute=item.rate_limit_per_minute,
                    max_input_chars=item.max_input_chars,
                    updated_by=actor.id,
                )
                self._session.add(row)
            else:
                row.daily_request_limit = item.daily_request_limit
                row.rate_limit_per_minute = item.rate_limit_per_minute
                row.max_input_chars = item.max_input_chars
                row.updated_by = actor.id
            result.append(row)
        await self._session.flush()
        await AuditService(self._session).log(
            actor_id=actor.id,
            action="QUOTA_UPDATE",
            target_type="quota_policy",
            detail={"items": [item.model_dump() for item in items]},
        )
        return result