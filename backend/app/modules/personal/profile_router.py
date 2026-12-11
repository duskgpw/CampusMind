"""个人档案/偏好/记忆端点（V1.1_API_DESIGN.md §三.1 §三.2，C-PERSONAL-PROFILE@1）。

变量名 `personal_profile_router` 供 T9 按 C-ROUTER-WIRING@1 装配；前缀 /api/v1/personal。
正常响应由端点自行返回 Envelope（main.py 无自动包装中间件），错误路径只 raise AppError。
PATCH /profile 以原始 dict 接收请求体，由 ProfileService 实现 B-06 的 403/422 判定顺序。
"""

import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import User
from app.modules.personal.memory_service import PreferenceMemoryService
from app.modules.personal.profile_service import ProfileService
from app.modules.personal.schemas import (
    MemoryCreate,
    MemoryOut,
    MemoryType,
    PreferenceOut,
    PreferenceUpsert,
    ProfileOut,
)

personal_profile_router = APIRouter(prefix="/api/v1/personal", tags=["personal"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _profile_service(db: AsyncSession, user: User) -> ProfileService:
    return ProfileService(db, user)


def _memory_service(db: AsyncSession, user: User) -> PreferenceMemoryService:
    return PreferenceMemoryService(db, user)


# ---------- 档案 ----------


@personal_profile_router.get("/profile", response_model=Envelope[ProfileOut])
async def get_profile(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[ProfileOut]:
    data = await _profile_service(db, current_user).get_profile()
    return Envelope(message="查询成功", data=data, request_id=_request_id(request))


@personal_profile_router.patch("/profile", response_model=Envelope[ProfileOut])
async def update_profile(
    request: Request,
    payload: dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[ProfileOut]:
    """白名单仅 phone_mock/bio；命中关键字段 403 FORBIDDEN，其余白名单外字段 422。"""
    data = await _profile_service(db, current_user).update_self_profile(payload)
    return Envelope(message="档案已更新", data=data, request_id=_request_id(request))


# ---------- 偏好 ----------


@personal_profile_router.get("/preferences", response_model=Envelope[list[PreferenceOut]])
async def list_preferences(
    request: Request,
    pref_category: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[list[PreferenceOut]]:
    preferences = await _memory_service(db, current_user).list_preferences(pref_category)
    data = [PreferenceOut.model_validate(item) for item in preferences]
    return Envelope(message="查询成功", data=data, request_id=_request_id(request))


@personal_profile_router.put("/preferences", response_model=Envelope[PreferenceOut])
async def upsert_preference(
    request: Request,
    payload: PreferenceUpsert,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[PreferenceOut]:
    pref = await _memory_service(db, current_user).upsert_preference(payload)
    return Envelope(
        message="偏好已保存",
        data=PreferenceOut.model_validate(pref),
        request_id=_request_id(request),
    )


@personal_profile_router.delete("/preferences/{pref_id}", response_model=Envelope[None])
async def delete_preference(
    request: Request,
    pref_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[None]:
    await _memory_service(db, current_user).delete_preference(pref_id)
    return Envelope(message="偏好已删除", data=None, request_id=_request_id(request))


# ---------- 记忆 ----------


@personal_profile_router.get("/memories", response_model=Envelope[PageData[MemoryOut]])
async def list_memories(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    memory_type: MemoryType | None = Query(None),
    is_confirmed: bool | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[PageData[MemoryOut]]:
    total, items = await _memory_service(db, current_user).list_memories(
        page=page,
        page_size=page_size,
        memory_type=memory_type,
        is_confirmed=is_confirmed,
    )
    data = PageData(
        items=[MemoryOut.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )
    return Envelope(message="查询成功", data=data, request_id=_request_id(request))


@personal_profile_router.post("/memories", response_model=Envelope[MemoryOut])
async def create_memory(
    request: Request,
    payload: MemoryCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[MemoryOut]:
    memory = await _memory_service(db, current_user).create_memory(payload)
    return Envelope(
        message="记忆已创建",
        data=MemoryOut.model_validate(memory),
        request_id=_request_id(request),
    )


@personal_profile_router.post(
    "/memories/{memory_id}/confirm", response_model=Envelope[MemoryOut]
)
async def confirm_memory(
    request: Request,
    memory_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[MemoryOut]:
    memory = await _memory_service(db, current_user).confirm_memory(memory_id)
    return Envelope(
        message="记忆已确认",
        data=MemoryOut.model_validate(memory),
        request_id=_request_id(request),
    )


@personal_profile_router.delete("/memories/{memory_id}", response_model=Envelope[None])
async def delete_memory(
    request: Request,
    memory_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[None]:
    await _memory_service(db, current_user).delete_memory(memory_id)
    return Envelope(message="记忆已删除", data=None, request_id=_request_id(request))