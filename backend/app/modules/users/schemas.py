"""用户模块请求/响应 Schema（API_SPECIFICATION.md §3.2 / §7.1）。"""

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 登录邮箱统一转小写存储（DATABASE_DESIGN.md §3.2）
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def normalize_email(value: str) -> str:
    """去空白、转小写并校验格式；不合法抛 ValueError（→ 422 VALIDATION_ERROR）。"""
    email = value.strip().lower()
    if not _EMAIL_RE.match(email):
        raise ValueError("邮箱格式不正确")
    return email


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    display_name: str
    campus_id_no: str | None = None
    department: str | None = None
    role: str
    status: str
    must_change_password: bool
    last_login_at: datetime | None = None
    created_at: datetime


class QuotaSummaryOut(BaseModel):
    """当日额度摘要（字段名按 API_SPEC §3.2，值由 C-QUOTA-SVC@1 quota_summary 映射）。"""

    limit: int | None = None
    used: int
    remaining: int | None = None
    is_unlimited: bool


class MeResponse(BaseModel):
    """GET/PATCH /users/me 响应：本人信息（不含 status）+ 当日额度摘要。"""

    id: uuid.UUID
    email: str
    display_name: str
    campus_id_no: str | None = None
    department: str | None = None
    role: str
    must_change_password: bool
    quota: QuotaSummaryOut


class UpdateMeRequest(BaseModel):
    # 仅允许本人三项资料字段：Schema 层面杜绝经此接口修改 role/status（API_SPEC §3.2）
    display_name: str | None = Field(default=None, min_length=1, max_length=64)
    campus_id_no: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=128)


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class AdminUserCreate(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=64)
    # 受控新增仅允许 TEACHER/STUDENT（API_SPEC §7.1；ADMIN 账号由 CLI 受控创建）
    role: Literal["TEACHER", "STUDENT"]
    campus_id_no: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=128)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        return normalize_email(value)


class UserStatusUpdate(BaseModel):
    status: Literal["ACTIVE", "DISABLED"]


class UserRoleUpdate(BaseModel):
    role: Literal["STUDENT", "TEACHER", "ADMIN"]


class ResetPasswordResponse(BaseModel):
    """临时密码一次性明文，供管理员线下告知；服务端不留存（严禁写入日志/审计）。"""

    user_id: uuid.UUID
    temp_password: str
    must_change_password: bool