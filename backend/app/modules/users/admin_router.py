"""管理端用户管控端点（API_SPECIFICATION.md §7.1 P0 部分）。

全部端点强制 ADMIN；所有写操作在事务内经 AuditService.log 记审计，
禁用/角色变更于事务提交后即时吊销目标用户会话（R1 / design.md §2.3 #7）。
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_client_ip, get_current_user, require_roles
from app.common.exceptions import NotFoundError
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.core.redis import get_redis
from app.models import User
from app.modules.users import service
from app.modules.users.schemas import (
    AdminUserCreate,
    ResetPasswordResponse,
    UserOut,
    UserRoleUpdate,
    UserStatusUpdate,
)

admin_users_router = APIRouter(prefix="/api/v1/admin/users", tags=["admin-users"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _client_ip(request: Request) -> str:
    return get_client_ip(request)


async def _get_tenant_user_or_404(session: AsyncSession, tenant_id: UUID, user_id: UUID) -> User:
    # 跨租户一律 404，不泄露资源存在性
    user = await session.get(User, user_id)
    if user is None or user.tenant_id != tenant_id:
        raise NotFoundError("用户不存在")
    return user


@admin_users_router.get("", response_model=Envelope[PageData[UserOut]])
async def list_users(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    role: Literal["STUDENT", "TEACHER", "ADMIN"] | None = Query(default=None),
    status: Literal["ACTIVE", "DISABLED"] | None = Query(default=None),
    keyword: str | None = Query(default=None, max_length=128),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[PageData[UserOut]]:
    items, total = await service.list_users(
        session,
        tenant_id=current_user.tenant_id,
        role=role,
        status=status,
        keyword=keyword,
        page=page,
        page_size=page_size,
    )
    data = PageData(
        items=[UserOut.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )
    return Envelope(data=data, request_id=_request_id(request))


@admin_users_router.post("", response_model=Envelope[UserOut], status_code=201)
async def create_user(
    payload: AdminUserCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
) -> Envelope[UserOut]:
    user = await service.create_user_by_admin(
        session,
        actor=current_user,
        tenant_id=current_user.tenant_id,
        email=payload.email,
        password=payload.password,
        display_name=payload.display_name,
        role=payload.role,
        campus_id_no=payload.campus_id_no,
        department=payload.department,
        ip_address=_client_ip(request),
    )
    return Envelope(
        message="用户创建成功", data=UserOut.model_validate(user), request_id=_request_id(request)
    )


@admin_users_router.patch("/{user_id}/status", response_model=Envelope[UserOut])
async def change_user_status(
    user_id: UUID,
    payload: UserStatusUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
    redis: Redis = Depends(get_redis),
) -> Envelope[UserOut]:
    target = await _get_tenant_user_or_404(session, current_user.tenant_id, user_id)
    await service.change_user_status(
        session,
        redis,
        actor=current_user,
        target=target,
        new_status=payload.status,
        ip_address=_client_ip(request),
    )
    return Envelope(
        message="状态更新成功",
        data=UserOut.model_validate(target),
        request_id=_request_id(request),
    )


@admin_users_router.patch("/{user_id}/role", response_model=Envelope[UserOut])
async def change_user_role(
    user_id: UUID,
    payload: UserRoleUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
    redis: Redis = Depends(get_redis),
) -> Envelope[UserOut]:
    target = await _get_tenant_user_or_404(session, current_user.tenant_id, user_id)
    await service.change_user_role(
        session,
        redis,
        actor=current_user,
        target=target,
        new_role=payload.role,
        ip_address=_client_ip(request),
    )
    return Envelope(
        message="角色更新成功",
        data=UserOut.model_validate(target),
        request_id=_request_id(request),
    )


@admin_users_router.post("/{user_id}/reset-password", response_model=Envelope[ResetPasswordResponse])
async def reset_user_password(
    user_id: UUID,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _admin_guard: object = Depends(require_roles("ADMIN")),
    redis: Redis = Depends(get_redis),
) -> Envelope[ResetPasswordResponse]:
    target = await _get_tenant_user_or_404(session, current_user.tenant_id, user_id)
    temp_password = await service.reset_user_password(
        session,
        actor=current_user,
        target=target,
        ip_address=_client_ip(request),
        redis=redis,
    )
    data = ResetPasswordResponse(
        user_id=target.id, temp_password=temp_password, must_change_password=True
    )
    return Envelope(message="密码已重置", data=data, request_id=_request_id(request))