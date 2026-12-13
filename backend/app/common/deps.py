"""FastAPI 鉴权依赖（design.md C-SECURITY@1）：租户解析、当前用户解析、RBAC 守卫。

get_current_user 校验链：Bearer 解析 → decode JWT（过期/非法 → TokenRevokedError）
→ Redis 黑名单 jti 与账号吊销键 user_revoked 必查 → 查 DB 最新 status/role
（DISABLED → TokenRevokedError），确保吊销与禁用即时生效、权限变更即时生效。
"""

import ipaddress
import uuid

from fastapi import Depends, Request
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


def _trusted_proxy_networks() -> list[ipaddress._BaseNetwork]:
    """将 settings.TRUSTED_PROXY_CIDRS 解析为网段列表（忽略非法项）。"""
    networks: list[ipaddress._BaseNetwork] = []
    for raw in settings.TRUSTED_PROXY_CIDRS.split(","):
        candidate = raw.strip()
        if not candidate:
            continue
        try:
            networks.append(ipaddress.ip_network(candidate, strict=False))
        except ValueError:
            continue
    return networks


def _normalize_ip(value: str | None) -> str | None:
    """校验并规范化单个 IP；非法或空返回 None。"""
    if not value:
        return None
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def _is_trusted_proxy(ip_str: str, networks: list[ipaddress._BaseNetwork]) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return any(ip.version == net.version and ip in net for net in networks)


def get_client_ip(request: Request) -> str:
    """提取客户端真实 IP，仅信任可信代理链上的转发头。

    仅当直连对端（request.client.host）落在 TRUSTED_PROXY_CIDRS 内时才采信
    X-Forwarded-For / X-Real-IP；否则忽略可伪造的转发头，避免绕过限流或污染审计。
    可信链下取 X-Forwarded-For 从右向左第一个非可信跳为真实客户端；任何 IP 校验
    失败均回退直连地址。返回值长度不超过 45（IPv6 文本上限）。
    """
    direct_host = request.client.host if request.client else None
    direct_ip = _normalize_ip(direct_host)
    networks = _trusted_proxy_networks()

    if direct_ip is not None and _is_trusted_proxy(direct_ip, networks):
        xff = request.headers.get("x-forwarded-for")
        if xff:
            hops = [hop.strip() for hop in xff.split(",") if hop.strip()]
            for hop in reversed(hops):
                normalized = _normalize_ip(hop)
                if normalized is None or _is_trusted_proxy(normalized, networks):
                    continue
                return normalized[:45]
            # 全部跳均落在可信网段：退化为最左（原始客户端）跳
            leftmost = _normalize_ip(hops[0]) if hops else None
            if leftmost is not None:
                return leftmost[:45]
        xri = _normalize_ip(request.headers.get("x-real-ip"))
        if xri is not None:
            return xri[:45]

    if direct_ip is not None:
        return direct_ip[:45]
    return "unknown"


def _is_token_revoked_by_marker(revoked_raw: str, *, jti: str, claims: dict) -> bool:
    if revoked_raw == "1":
        return True
    revoked_ts_str, _, exempt_jti = revoked_raw.partition(":")
    if exempt_jti and jti == exempt_jti:
        return False
    try:
        revoked_ns = int(revoked_ts_str)
    except ValueError:
        return True
    token_iat_ns = claims.get("iat_ns")
    if isinstance(token_iat_ns, int):
        return token_iat_ns <= revoked_ns
    iat = claims.get("iat")
    if isinstance(iat, (int, float)):
        return int(iat * 1_000_000_000) <= revoked_ns
    return True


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
    revoked_raw = await redis.get(f"{_USER_REVOKED_PREFIX}{user_id}")
    if revoked_raw and _is_token_revoked_by_marker(revoked_raw, jti=jti, claims=claims):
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