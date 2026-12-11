"""personal 模块 Pydantic Schema（V1.1_API_DESIGN.md §三.1 / §三.2，C-PERSONAL-PROFILE@1）。

`PATCH /api/v1/personal/profile` 故意不用 Pydantic 模型直接接收请求体：B-06 要求
「命中关键字段 → 403 FORBIDDEN」先于「白名单外字段 → 422 VALIDATION_ERROR」判定，
若交给 Pydantic 先行解析，关键字段会在 422 阶段被拦截，违反 B-06。路由层接收
原始 dict，由 ProfileService 完成两级判定后再用 `ProfileSelfUpdate` 校验取值。
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MemoryType = Literal["FACT", "PREFERENCE", "TASK_SUMMARY", "INFERENCE"]


class ProfileOut(BaseModel):
    """本人档案：`personal_profiles` 全字段 + 关联 `users` 基础信息（G-10 真源分列）。"""

    id: uuid.UUID
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    profile_type: str
    full_name: str
    student_or_staff_no: str | None
    college: str | None
    major: str | None
    grade: str | None
    class_name: str | None
    class_id: uuid.UUID | None
    dorm_building: str | None
    dorm_room: str | None
    title: str | None
    office_location: str | None
    teaching_courses: list[Any] = []
    has_disciplinary_penalty: bool
    phone_mock: str | None
    bio: str | None
    is_mock_data: bool
    # 以下取自 users（账户真源，不经本接口写入）
    email: str
    display_name: str
    role: str
    status: str
    # users.status 的布尔投影，与 API 设计中的账户字段 is_active 对齐
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ProfileSelfUpdate(BaseModel):
    """`PATCH /personal/profile` 白名单取值校验（G-10：仅 phone_mock / bio）。"""

    model_config = ConfigDict(extra="forbid")

    phone_mock: str | None = Field(default=None, max_length=32)
    bio: str | None = None


class PreferenceUpsert(BaseModel):
    """主动偏好新增/更新（按 user + pref_category + pref_key 唯一口径 upsert）。"""

    pref_category: str = Field(min_length=1, max_length=32)
    pref_key: str = Field(min_length=1, max_length=64)
    # JSONB 列承载任意 JSON 值，不在 Schema 层收窄以兼容作息/风格等不同偏好结构
    pref_value: Any
    description: str | None = Field(default=None, max_length=255)
    is_active: bool = True


class PreferenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    pref_category: str
    pref_key: str
    pref_value: Any
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class MemoryCreate(BaseModel):
    """用户主动创建确定性记忆：memory_source 固定 USER_EXPLICIT，is_confirmed 固定 True。"""

    memory_type: MemoryType
    content: str = Field(min_length=1)
    expires_at: datetime | None = None


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    memory_type: str
    memory_source: str
    content: str
    is_confirmed: bool
    source_conversation_id: uuid.UUID | None
    expires_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AuthorizedContextEntry(BaseModel):
    """授权上下文条目：偏好与记忆合并后按 updated_at 倒序排布。"""

    kind: Literal["preference", "memory"]
    id: uuid.UUID
    content: str
    updated_at: datetime
    pref_category: str | None = None
    pref_key: str | None = None
    pref_value: Any = None
    memory_type: str | None = None
    memory_source: str | None = None


class AuthorizedContext(BaseModel):
    """`build_authorized_context` 返回值：entries 为合并排序后的前 limit 条。"""

    user_id: uuid.UUID
    entries: list[AuthorizedContextEntry]
    preferences: list[PreferenceOut]
    memories: list[MemoryOut]
    total: int