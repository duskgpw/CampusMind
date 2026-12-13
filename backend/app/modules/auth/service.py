"""认证业务逻辑（T5）。

事务边界（design.md §2.3 #8）：register 单事务 INSERT users，uq_users_tenant_email
冲突 → 400（并发注册防重）；login 更新 last_login_at 为独立小事务。logout 将当前
JWT 的 jti 写入 Redis 黑名单（键 token_blacklist:{jti}，TTL=剩余有效期，C-SECURITY@1）。
"""

import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import BadRequestError, UnauthorizedError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.models import User
from app.modules.personal.profile_service import ensure_profile

logger = logging.getLogger(__name__)

PASSWORD_MIN_LENGTH = 8
_DUMMY_PASSWORD_HASH = hash_password("CampusMindDummyPass123")


def validate_password_strength(plain: str) -> None:
    """密码规则：≥8 位且同时包含字母与数字（API_SPECIFICATION.md §3.1）。"""
    if len(plain) < PASSWORD_MIN_LENGTH:
        raise BadRequestError("密码长度至少为 8 位")
    if not any(ch.isalpha() for ch in plain) or not any(ch.isdigit() for ch in plain):
        raise BadRequestError("密码必须同时包含字母和数字")


async def get_user_by_email(
    session: AsyncSession, *, tenant_id: uuid.UUID, email: str
) -> User | None:
    stmt = select(User).where(User.tenant_id == tenant_id, User.email == email)
    return (await session.execute(stmt)).scalar_one_or_none()


async def register_user(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    email: str,
    password: str,
    display_name: str,
    campus_id_no: str | None,
    department: str | None,
) -> User:
    """注册强制创建 role=STUDENT、status=ACTIVE 账号：忽略请求体中任何角色字段（R1）。"""
    validate_password_strength(password)
    user = User(
        tenant_id=tenant_id,
        email=email,
        display_name=display_name,
        campus_id_no=campus_id_no,
        department=department,
        password_hash=await asyncio.to_thread(hash_password, password),
        role="STUDENT",
        status="ACTIVE",
        must_change_password=False,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        # 并发注册防重：唯一索引 uq_users_tenant_email 兜底（design.md §2.3 #8）
        raise BadRequestError("该邮箱已被注册") from exc
    # 注册即建档（P1-07）：同一事务写入个人档案，避免真实注册用户 GET /personal/profile 恒 404
    await ensure_profile(session, user, commit=False)
    await session.commit()
    return user


async def authenticate_user(
    session: AsyncSession, *, tenant_id: uuid.UUID, email: str, password: str
) -> User:
    """校验凭据与 ACTIVE 状态；账号不存在、密码错误、被禁用均走 Argon2id 并统一文案防枚举。"""
    user = await get_user_by_email(session, tenant_id=tenant_id, email=email)
    if user is None:
        await asyncio.to_thread(verify_password, password, _DUMMY_PASSWORD_HASH)
        raise UnauthorizedError("邮箱或密码不正确")
    # 禁用账号同样完整校验一次哈希，避免通过响应时间区分账号状态
    password_ok = await asyncio.to_thread(verify_password, password, user.password_hash)
    if not password_ok or user.status != "ACTIVE":
        raise UnauthorizedError("邮箱或密码不正确")
    return user


async def touch_last_login(session: AsyncSession, user: User) -> None:
    """登录成功后更新 last_login_at（独立小事务，design.md §2.3 #8）。"""
    user.last_login_at = datetime.now(timezone.utc)
    await session.commit()


def issue_access_token(user: User) -> str:
    return create_access_token(
        user_id=str(user.id), role=user.role, tenant_id=str(user.tenant_id)
    )


async def revoke_token(redis: Redis, token: str) -> None:
    """登出：当前 JWT 的 jti 写入黑名单，TTL=剩余有效期（C-SECURITY@1）。"""
    payload = decode_access_token(token)
    jti = payload.get("jti")
    if not jti:
        return
    exp = payload.get("exp")
    ttl = int(exp - time.time()) if isinstance(exp, (int, float)) else 0
    if ttl > 0:
        await redis.set(f"token_blacklist:{jti}", "1", ex=ttl)