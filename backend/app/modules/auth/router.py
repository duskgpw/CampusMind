"""认证端点（API_SPECIFICATION.md §3.1）。

register / login 为公开接口并按来源 IP 限流（10 次/分钟，task.md T5 交付要求）；
logout 将当前 jti 写入 Redis 黑名单（C-SECURITY@1）。
"""

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_client_ip, get_current_tenant, get_current_user
from app.common.exceptions import UnauthorizedError
from app.common.rate_limit import enforce_rate_limit
from app.common.schemas import Envelope
from app.core.database import get_db
from app.core.redis import get_redis
from app.models import Tenant, User
from app.modules.auth import service
from app.modules.auth.schemas import LoginRequest, RegisterRequest, TokenResponse
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

AUTH_RATE_LIMIT_PER_MINUTE = 10
_bearer = HTTPBearer(auto_error=False)


def _client_ip(request: Request) -> str:
    return get_client_ip(request)


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.post("/register", response_model=Envelope[TokenResponse])
async def register(
    payload: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_current_tenant),
    redis: Redis = Depends(get_redis),
) -> Envelope[TokenResponse]:
    await enforce_rate_limit(
        redis, f"rl:auth:register:{_client_ip(request)}", AUTH_RATE_LIMIT_PER_MINUTE
    )
    user = await service.register_user(
        session,
        tenant_id=tenant.id,
        email=payload.email,
        password=payload.password,
        display_name=payload.display_name,
        campus_id_no=payload.campus_id_no,
        department=payload.department,
    )
    data = TokenResponse(
        access_token=service.issue_access_token(user),
        user=UserOut.model_validate(user),
    )
    return Envelope(message="注册成功", data=data, request_id=_request_id(request))


@router.post("/login", response_model=Envelope[TokenResponse])
async def login(
    payload: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_current_tenant),
    redis: Redis = Depends(get_redis),
) -> Envelope[TokenResponse]:
    await enforce_rate_limit(
        redis, f"rl:auth:login:{_client_ip(request)}", AUTH_RATE_LIMIT_PER_MINUTE
    )
    # 账号维度分钟级限流：防止分布式/轮换 IP 对同一账号的撞库与暴力枚举（同一 email 第 11 次即 429）
    await enforce_rate_limit(
        redis,
        f"rl:auth:login:email:{payload.email.strip().lower()}",
        AUTH_RATE_LIMIT_PER_MINUTE,
    )
    user = await service.authenticate_user(
        session, tenant_id=tenant.id, email=payload.email, password=payload.password
    )
    await service.touch_last_login(session, user)
    data = TokenResponse(
        access_token=service.issue_access_token(user),
        user=UserOut.model_validate(user),
    )
    return Envelope(message="登录成功", data=data, request_id=_request_id(request))


@router.post("/logout", response_model=Envelope)
async def logout(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    _current_user: User = Depends(get_current_user),
    redis: Redis = Depends(get_redis),
) -> Envelope:
    if credentials is None:
        raise UnauthorizedError("缺少访问令牌")
    await service.revoke_token(redis, credentials.credentials)
    return Envelope(message="已退出登录", request_id=_request_id(request))