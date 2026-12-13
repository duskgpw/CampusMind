"""用户业务逻辑（T5）：个人资料 / 改密 / 管理端用户管控与审计。

管理写操作事务边界（design.md §2.3 #7）：单事务 UPDATE users + AuditService.log
（审计不自行 commit）；Redis 吊销键写于事务提交后，Redis 失败仅记日志不回滚
（TTL 跟随 JWT 有效期兜底）。
"""

import asyncio
import logging
import secrets
import string
import uuid

from redis.asyncio import Redis
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import BadRequestError
from app.core.config import settings
from app.core.security import hash_password, next_monotonic_ns, verify_password
from app.models import User
from app.modules.audit.service import AuditService
from app.modules.auth.service import validate_password_strength
from app.modules.personal.profile_service import ensure_profile
from app.modules.quotas.service import QuotaService
from app.modules.users.schemas import MeResponse, QuotaSummaryOut

logger = logging.getLogger(__name__)

# 吊销键 user_revoked:{user_id} 的 TTL（C-SECURITY@1）：与 JWT 有效期联动，
# 标记存续期间任何仍可校验通过的旧 token 都会被拒。
REVOCATION_TTL_SECONDS = max(1, settings.ACCESS_TOKEN_EXPIRE_HOURS * 3600)
_TEMP_PASSWORD_LENGTH = 12
_TEMP_PASSWORD_ALPHABET = string.ascii_letters + string.digits


async def update_own_profile(session: AsyncSession, user: User, updates: dict) -> User:
    """PATCH /me：仅更新 display_name / campus_id_no / department（role/status 不在 Schema）。

    display_name 显式传 null 时忽略（NOT NULL 约束）；其余两字段显式 null 表示清空。
    """
    if updates.get("display_name") is not None:
        user.display_name = updates["display_name"]
    if "campus_id_no" in updates:
        user.campus_id_no = updates["campus_id_no"]
    if "department" in updates:
        user.department = updates["department"]
    await session.commit()
    return user


async def change_own_password(
    session: AsyncSession,
    user: User,
    *,
    old_password: str,
    new_password: str,
    redis: Redis | None = None,
    current_jti: str | None = None,
) -> None:
    if not await asyncio.to_thread(verify_password, old_password, user.password_hash):
        raise BadRequestError("旧密码不正确")
    validate_password_strength(new_password)
    user.password_hash = await asyncio.to_thread(hash_password, new_password)
    # 改密成功即清除管理员重置密码标记（API_SPECIFICATION.md §3.2）
    user.must_change_password = False
    await session.commit()
    if redis is not None:
        await _write_revocation_marker(redis, user.id, exempt_jti=current_jti)


async def build_me_response(session: AsyncSession, redis: Redis, user: User) -> MeResponse:
    """GET/PATCH /me 响应体：用户信息 + 当日额度摘要（调用 C-QUOTA-SVC@1 quota_summary）。"""
    summary = await QuotaService(session, redis, str(user.tenant_id)).quota_summary(user=user)
    quota = QuotaSummaryOut(
        limit=summary.get("daily_limit"),
        used=int(summary.get("used_today") or 0),
        remaining=summary.get("remaining_today"),
        is_unlimited=bool(summary.get("is_unlimited")),
    )
    return MeResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        campus_id_no=user.campus_id_no,
        department=user.department,
        role=user.role,
        must_change_password=user.must_change_password,
        quota=quota,
    )


async def list_users(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    role: str | None,
    status: str | None,
    keyword: str | None,
    page: int,
    page_size: int,
) -> tuple[list[User], int]:
    """分页查询用户列表；keyword 模糊匹配邮箱/姓名/学工号（API_SPECIFICATION.md §7.1）。"""
    conditions = [User.tenant_id == tenant_id]
    if role:
        conditions.append(User.role == role)
    if status:
        conditions.append(User.status == status)
    if keyword:
        pattern = f"%{keyword}%"
        conditions.append(
            or_(
                User.email.ilike(pattern),
                User.display_name.ilike(pattern),
                User.campus_id_no.ilike(pattern),
            )
        )
    total = (
        await session.execute(select(func.count()).select_from(User).where(*conditions))
    ).scalar_one()
    stmt = (
        select(User)
        .where(*conditions)
        .order_by(User.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list((await session.execute(stmt)).scalars().all())
    return items, int(total)


async def create_user_by_admin(
    session: AsyncSession,
    *,
    actor: User,
    tenant_id: uuid.UUID,
    email: str,
    password: str,
    display_name: str,
    role: str,
    campus_id_no: str | None,
    department: str | None,
    ip_address: str | None,
) -> User:
    """受控新增 TEACHER/STUDENT：单事务 INSERT users + 审计（design.md §2.3 #7）。"""
    validate_password_strength(password)
    user = User(
        tenant_id=tenant_id,
        email=email,
        display_name=display_name,
        campus_id_no=campus_id_no,
        department=department,
        password_hash=await asyncio.to_thread(hash_password, password),
        role=role,
        status="ACTIVE",
        must_change_password=False,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        # uq_users_tenant_email 并发兜底
        raise BadRequestError("该邮箱已被注册") from exc
    # 管理端建号同样建档（P1-07），与审计并入同一事务提交
    await ensure_profile(session, user, commit=False)
    await AuditService(session).log(
        actor_id=str(actor.id),
        action="USER_CREATE",
        target_type="user",
        target_id=str(user.id),
        detail={"email": user.email, "role": role},
        ip_address=ip_address,
    )
    await session.commit()
    return user


async def change_user_status(
    session: AsyncSession,
    redis: Redis,
    *,
    actor: User,
    target: User,
    new_status: str,
    ip_address: str | None,
) -> None:
    """启用/禁用账号：禁止禁用自己；末位有效 ADMIN 不可禁用；提交后写 Redis 吊销标记。

    复启用同样写入更新（更大）的单调纳秒标记而非删除，禁用前签发的旧 JWT 因
    iat_ns 小于新标记继续被拒，避免"复活"旧会话。
    """
    if new_status == "DISABLED" and target.id == actor.id:
        raise BadRequestError("不能禁用自己")
    if new_status == "DISABLED" and target.role == "ADMIN" and target.status == "ACTIVE":
        if await _count_active_admins(session, target.tenant_id) <= 1:
            raise BadRequestError("不能禁用最后一个有效管理员")
    old_status = target.status
    target.status = new_status
    action = "USER_DISABLE" if new_status == "DISABLED" else "USER_ENABLE"
    await AuditService(session).log(
        actor_id=str(actor.id),
        action=action,
        target_type="user",
        target_id=str(target.id),
        detail={"old_status": old_status, "new_status": new_status},
        ip_address=ip_address,
    )
    await session.commit()
    await _write_revocation_marker(redis, target.id)


async def change_user_role(
    session: AsyncSession,
    redis: Redis,
    *,
    actor: User,
    target: User,
    new_role: str,
    ip_address: str | None,
) -> None:
    """角色变更：末位有效 ADMIN 自降 → 400；同值变更仍记录审计（design.md §2.3 #7）。"""
    if target.role == "ADMIN" and new_role != "ADMIN" and target.status == "ACTIVE":
        if await _count_active_admins(session, target.tenant_id) <= 1:
            raise BadRequestError("不能降级最后一个有效管理员")
    old_role = target.role
    target.role = new_role
    await AuditService(session).log(
        actor_id=str(actor.id),
        action="USER_ROLE_CHANGE",
        target_type="user",
        target_id=str(target.id),
        detail={"old_role": old_role, "new_role": new_role},
        ip_address=ip_address,
    )
    await session.commit()
    # 角色变更即时吊销目标用户会话（R1）
    await _write_revocation_marker(redis, target.id)


async def reset_user_password(
    session: AsyncSession,
    *,
    actor: User,
    target: User,
    ip_address: str | None,
    redis: Redis | None = None,
) -> str:
    """生成高强度临时密码返回一次性明文，并置 must_change_password（API_SPECIFICATION.md §7.1）。"""
    temp_password = _generate_temp_password()
    target.password_hash = await asyncio.to_thread(hash_password, temp_password)
    target.must_change_password = True
    await AuditService(session).log(
        actor_id=str(actor.id),
        action="USER_PASSWORD_RESET",
        target_type="user",
        target_id=str(target.id),
        # 严禁在审计/日志写入任何明文密码
        detail={"must_change_password": True},
        ip_address=ip_address,
    )
    await session.commit()
    if redis is not None:
        await _write_revocation_marker(redis, target.id)
    return temp_password


async def _count_active_admins(session: AsyncSession, tenant_id: uuid.UUID) -> int:
    """加行锁统计租户内 ACTIVE 管理员数量，防止并发自降/互禁导致活跃管理员归零。"""
    admin_ids = (
        await session.execute(
            select(User.id)
            .where(
                User.tenant_id == tenant_id,
                User.role == "ADMIN",
                User.status == "ACTIVE",
            )
            .with_for_update()
        )
    ).scalars().all()
    return len(admin_ids)


async def _write_revocation_marker(
    redis: Redis,
    user_id: uuid.UUID,
    *,
    exempt_jti: str | None = None,
) -> None:
    """吊销键写于事务提交后（design.md §2.3 #7）：始终写入单调纳秒时间戳。

    覆盖更早的标记（含复启用场景），使此前签发的 token 因 iat_ns 更小而继续失效；
    之后重新登录的新 token iat_ns 更大，立即可用。exempt_jti 用于改密时保留当前会话。
    """
    try:
        key = f"user_revoked:{user_id}"
        marker = f"{next_monotonic_ns()}:{exempt_jti}" if exempt_jti else str(next_monotonic_ns())
        await redis.set(key, marker, ex=REVOCATION_TTL_SECONDS)
    except Exception:
        logger.warning(
            "user_revoked 键写入失败 user_id=%s（依赖 TTL %ss 兜底）",
            user_id,
            REVOCATION_TTL_SECONDS,
            exc_info=True,
        )


def _generate_temp_password() -> str:
    """secrets 生成 12 位临时密码，保证同时含字母与数字，满足密码强度规则。"""
    while True:
        candidate = "".join(
            secrets.choice(_TEMP_PASSWORD_ALPHABET) for _ in range(_TEMP_PASSWORD_LENGTH)
        )
        if any(ch.isalpha() for ch in candidate) and any(ch.isdigit() for ch in candidate):
            return candidate