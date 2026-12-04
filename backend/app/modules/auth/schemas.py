"""认证模块请求/响应 Schema（API_SPECIFICATION.md §3.1）。"""

from pydantic import BaseModel, Field, field_validator

from app.modules.users.schemas import UserOut, normalize_email


class RegisterRequest(BaseModel):
    email: str = Field(max_length=255)
    # ≥8 位且含字母数字的完整校验由 service.validate_password_strength 执行
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=64)
    campus_id_no: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=128)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        return normalize_email(value)


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        return normalize_email(value)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut