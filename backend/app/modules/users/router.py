"""个人资料端点（API_SPECIFICATION.md §3.2 P0 部分）。"""

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user
from app.common.schemas import Envelope
from app.core.database import get_db
from app.core.redis import get_redis
from app.core.security import decode_access_token
from app.models import User
from app.modules.users import service
from app.modules.users.schemas import ChangePasswordRequest, MeResponse, UpdateMeRequest

router = APIRouter(prefix="/api/v1/users", tags=["users"])
_bearer = HTTPBearer(auto_error=False)


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("/me", response_model=Envelope[MeResponse])
async def get_me(
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    redis: Redis = Depends(get_redis),
) -> Envelope[MeResponse]:
    data = await service.build_me_response(session, redis, current_user)
    return Envelope(data=data, request_id=_request_id(request))


@router.patch("/me", response_model=Envelope[MeResponse])
async def update_me(
    payload: UpdateMeRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    redis: Redis = Depends(get_redis),
) -> Envelope[MeResponse]:
    user = await service.update_own_profile(
        session, current_user, payload.model_dump(exclude_unset=True)
    )
    data = await service.build_me_response(session, redis, user)
    return Envelope(message="资料更新成功", data=data, request_id=_request_id(request))


@router.post("/me/password", response_model=Envelope)
async def change_my_password(
    payload: ChangePasswordRequest,
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    redis: Redis = Depends(get_redis),
) -> Envelope:
    current_jti: str | None = None
    if credentials and credentials.credentials:
        current_jti = decode_access_token(credentials.credentials).get("jti")
    await service.change_own_password(
        session,
        current_user,
        old_password=payload.old_password,
        new_password=payload.new_password,
        redis=redis,
        current_jti=current_jti,
    )
    return Envelope(message="密码修改成功", request_id=_request_id(request))