"""Redis 异步客户端（design.md C-SECURITY@1）：连接池单例与连通性探针。

黑名单键 `token_blacklist:{jti}` 与账号吊销键 `user_revoked:{user_id}` 的写入
由 auth/users 模块（T5）在登出、禁用、角色变更时完成；本模块只提供连接与探针。
"""

from redis.asyncio import Redis

from app.core.config import settings

_client: Redis | None = None


def get_redis() -> Redis:
    """进程级单例；首次调用时按 settings.REDIS_URL 建立异步连接池。"""
    global _client
    if _client is None:
        _client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    return _client


async def check_redis_up() -> bool:
    """health 探针用：Redis PING 是否成功。"""
    try:
        await get_redis().ping()
        return True
    except Exception:
        return False