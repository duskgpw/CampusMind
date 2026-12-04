"""滑动窗口限流（design.md C-SECURITY@1）：Redis ZSET 时间戳窗口实现。

每个 key 维护一个 ZSET，score 为时间戳；每次请求滚动清理窗口外成员、写入当前
时间戳成员并统计窗口内数量，超限抛 RateLimitedError。
"""

import time
import uuid

from redis.asyncio import Redis

from app.common.exceptions import RateLimitedError

_WINDOW_SECONDS = 60


async def enforce_rate_limit(redis: Redis, key: str, limit_per_minute: int) -> None:
    now = time.time()
    window_start = now - _WINDOW_SECONDS
    member = f"{now:.6f}:{uuid.uuid4().hex}"

    pipe = redis.pipeline(transaction=True)
    pipe.zremrangebyscore(key, "-inf", window_start)
    pipe.zadd(key, {member: now})
    pipe.zcard(key)
    # TTL 略大于窗口，兜底清理无新增请求后的残留键
    pipe.expire(key, _WINDOW_SECONDS + 1)
    results = await pipe.execute()
    count = int(results[2])

    if count > limit_per_minute:
        raise RateLimitedError("请求过于频繁，请稍后再试")