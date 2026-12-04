"""FastAPI 鉴权依赖（design.md C-SECURITY@1）：租户解析、当前用户解析、RBAC 守卫。

get_current_user 校验链：Bearer 解析 → decode JWT（过期/非法 → TokenRevokedError）
→ Redis 黑名单 jti 与账号吊销键 user_revoked 必查 → 查 DB 最新 status/role
（DISABLED → TokenRevokedError），确保吊销与禁用即时生效、权限变更即时生效。
"""

import uuid

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import ForbiddenError, TokenRevokedError, UnauthorizedError
from app.core.config import settings
from app.core.database import get_db
from app.core.redis import get_redis
from app.core.security import decode_access_token
from app.models import Tenant, User

_bearer_scheme = HTTPBearer(auto_error=False)

_TOKEN_BLACKLIST_PREFIX = "token_blacklist:"
_USER_REVOKED_PREFIX = "user_revoked:"


async def get_current_tenant(session: AsyncSession = Depends(get_db)) -> Tenant:
    """按 settings.DEFAULT_TENANT_CODE 加载默认租户；未初始化时抛错交由 500 兜底提示。"""
    result = await session.execute(
        select(Tenant).where(Tenant.code == settings.DEFAULT_TENANT_CODE)
    )
    tenant = result.scalar_one_or_none()
    if tenant is None:
        raise RuntimeError(
            "默认租户未初始化，请先执行 `python -m app.cli init-system`"
        )
    return tenant


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("缺少认证凭证")

    claims = decode_access_token(credentials.credentials)
    jti: str | None = claims.get("jti")
    user_id: str | None = claims.get("sub")
    tenant_id: str | None = claims.get("tid")
    if not jti or not user_id or not tenant_id:
        raise TokenRevokedError("登录凭证无效，请重新登录")
    try:
        user_pk = uuid.UUID(user_id)
        tenant_pk = uuid.UUID(tenant_id)
    except ValueError as exc:
        raise TokenRevokedError("登录凭证无效，请重新登录") from exc

    redis = get_redis()
    if await redis.get(f"{_TOKEN_BLACKLIST_PREFIX}{jti}"):
        raise TokenRevokedError("登录凭证已注销，请重新登录")
    if await redis.get(f"{_USER_REVOKED_PREFIX}{user_id}"):
        raise TokenRevokedError("会话已被吊销，请重新登录")

    result = await session.execute(select(User).where(User.id == user_pk))
    user = result.scalar_one_or_none()
    if user is None:
        raise TokenRevokedError("账号不存在或已被移除")
    if user.tenant_id != tenant_pk:
        # 令牌租户与账号归属不一致，视为无效凭证（跨租户隔离）
        raise TokenRevokedError("登录凭证无效，请重新登录")
    if user.status != "ACTIVE":
        raise TokenRevokedError("账号已被停用")
    return user


def require_roles(*roles: str):
    """RBAC 依赖工厂：当前用户角色不在名单内 → ForbiddenError；否则放行并返回用户。"""

    async def _dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise ForbiddenError("当前角色无权执行该操作")
        return user

    return _dependency