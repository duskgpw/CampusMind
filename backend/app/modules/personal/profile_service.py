"""个人档案服务（V1.1_API_DESIGN.md §三.1、C-PERSONAL-PROFILE@1、C-ADMIN-CONTRACT@1）。

字段归属（G-10）：`phone_mock`/`bio` 为本人可写；`student_or_staff_no`/`college`/`major`/
`grade`/`class_id`/`title`/`role` 为管理员专写字段，本人 PATCH 命中即 403（B-06：不做
静默忽略、不降级为 422）；白名单外的其余字段统一 422 VALIDATION_ERROR。
管理端 `admin_update_profile` 走独立的写白名单（另含 `has_disciplinary_penalty`/
`phone_mock`/`bio`），用户或档案不存在一律 404 且不隐式建档。
写操作单次 commit（RFC-002）：档案更新与审计行在同一事务内提交。
"""

import logging
import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AppError, ForbiddenError, NotFoundError
from app.models import User
from app.modules.audit.service import AuditService
from app.modules.campus_sim.models import SimClass
from app.modules.personal.models import PersonalProfile
from app.modules.personal.schemas import ProfileOut, ProfileSelfUpdate

logger = logging.getLogger("app.personal.profile")

_PROFILE_TYPE_BY_ROLE = {"STUDENT": "STUDENT", "TEACHER": "TEACHER", "ADMIN": "ADMIN"}


def build_profile_for_user(user: User) -> PersonalProfile:
    """按账号信息构造初始档案；注册与管理端建号共用同一映射。"""
    return PersonalProfile(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        user_id=user.id,
        profile_type=_PROFILE_TYPE_BY_ROLE.get(user.role, "STUDENT"),
        full_name=user.display_name,
        student_or_staff_no=user.campus_id_no,
        college=user.department,
        teaching_courses=[],
        has_disciplinary_penalty=False,
        is_mock_data=False,
    )


async def ensure_profile(
    session: AsyncSession, user: User, *, commit: bool = True
) -> PersonalProfile:
    """幂等确保账号具有个人档案（注册/建号/GET 懒初始化共用）。

    INSERT ... ON CONFLICT DO NOTHING 依赖 uq_personal_profiles_user，并发请求
    同时首建时仅一方落库，另一方读取既有档案。commit=False 供调用方并入自身事务。
    """
    user_id, tenant_id = user.id, user.tenant_id
    profile = (
        await session.execute(
            select(PersonalProfile).where(
                PersonalProfile.user_id == user_id,
                PersonalProfile.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if profile is not None:
        return profile

    candidate = build_profile_for_user(user)
    values = {
        column.key: getattr(candidate, column.key)
        for column in PersonalProfile.__table__.columns
        if column.key != "created_at" and column.key != "updated_at"
    }
    await session.execute(
        pg_insert(PersonalProfile)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["user_id"])
    )
    if commit:
        await session.commit()
    return (
        await session.execute(
            select(PersonalProfile).where(
                PersonalProfile.user_id == user_id,
                PersonalProfile.tenant_id == tenant_id,
            )
        )
    ).scalar_one()


# G-10：这些字段只能经 PATCH /api/v1/admin/personal-profiles/{user_id} 修改
CRITICAL_PROFILE_FIELDS = frozenset(
    {
        "student_or_staff_no",
        "college",
        "major",
        "grade",
        "class_id",
        "title",
        "role",
    }
)

# G-10：PATCH /api/v1/personal/profile 的本人可写白名单
PROFILE_SELF_WRITABLE_FIELDS = frozenset({"phone_mock", "bio"})

# G-10 / C-ADMIN-CONTRACT@1：PATCH /api/v1/admin/personal-profiles/{user_id} 可写白名单
ADMIN_PROFILE_WRITABLE_FIELDS = frozenset(
    {
        "student_or_staff_no",
        "college",
        "major",
        "grade",
        "class_id",
        "title",
        "phone_mock",
        "bio",
        "has_disciplinary_penalty",
    }
)


class AdminProfileUpdate(BaseModel):
    """管理端档案写入取值校验；未提交字段不落库（以 model_fields_set 判定）。"""

    model_config = ConfigDict(extra="forbid")

    student_or_staff_no: str | None = Field(default=None, max_length=64)
    college: str | None = Field(default=None, max_length=128)
    major: str | None = Field(default=None, max_length=128)
    grade: str | None = Field(default=None, max_length=32)
    class_id: uuid.UUID | None = None
    title: str | None = Field(default=None, max_length=64)
    phone_mock: str | None = Field(default=None, max_length=32)
    bio: str | None = None
    # 用 Optional 区分「显式置 null」与「未提交」，null 由下方显式拒绝
    has_disciplinary_penalty: bool | None = None


class ProfileService:
    def __init__(self, session: AsyncSession, user: User) -> None:
        self.session = session
        self.user = user

    async def _load_profile(self) -> PersonalProfile:
        """按当前用户归属加载档案；不存在即 404（不做隐式建档，避免 GET 写库）。"""
        profile = (
            await self.session.execute(
                select(PersonalProfile).where(
                    PersonalProfile.user_id == self.user.id,
                    PersonalProfile.tenant_id == self.user.tenant_id,
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            raise NotFoundError("个人档案不存在")
        return profile

    def _to_out(self, profile: PersonalProfile, user: User | None = None) -> ProfileOut:
        """`user` 缺省为当前登录用户；管理端读他人档案时传目标用户。"""
        account = user or self.user
        return ProfileOut(
            id=profile.id,
            user_id=profile.user_id,
            tenant_id=profile.tenant_id,
            profile_type=profile.profile_type,
            full_name=profile.full_name,
            student_or_staff_no=profile.student_or_staff_no,
            college=profile.college,
            major=profile.major,
            grade=profile.grade,
            class_name=profile.class_name,
            class_id=profile.class_id,
            dorm_building=profile.dorm_building,
            dorm_room=profile.dorm_room,
            title=profile.title,
            office_location=profile.office_location,
            teaching_courses=profile.teaching_courses,
            has_disciplinary_penalty=profile.has_disciplinary_penalty,
            phone_mock=profile.phone_mock,
            bio=profile.bio,
            is_mock_data=profile.is_mock_data,
            email=account.email,
            display_name=account.display_name,
            role=account.role,
            status=account.status,
            is_active=account.status == "ACTIVE",
            created_at=profile.created_at,
            updated_at=profile.updated_at,
        )

    async def get_profile(self) -> ProfileOut:
        """GET 幂等懒初始化：账号缺档案时按账号信息补建，不再因缺失返回 404。"""
        return self._to_out(await ensure_profile(self.session, self.user))

    async def update_self_profile(self, payload: dict[str, Any]) -> ProfileOut:
        """本人档案 PATCH：B-06 判定顺序为关键字段 403 → 白名单外字段 422 → 写白名单字段。"""
        if not payload:
            raise AppError("请求体不能为空", code="VALIDATION_ERROR", http_status=422)

        critical = sorted(CRITICAL_PROFILE_FIELDS & set(payload))
        if critical:
            names = "、".join(critical)
            raise ForbiddenError(f"字段 {names} 属管理员维护字段，仅可通过管理员接口修改")

        unknown = sorted(set(payload) - PROFILE_SELF_WRITABLE_FIELDS)
        if unknown:
            names = "、".join(unknown)
            raise AppError(
                f"字段 {names} 不在本人档案可写白名单内",
                code="VALIDATION_ERROR",
                http_status=422,
            )

        try:
            validated = ProfileSelfUpdate.model_validate(payload)
        except ValidationError as exc:
            raise AppError("参数校验失败", code="VALIDATION_ERROR", http_status=422) from exc

        profile = await ensure_profile(self.session, self.user)
        # model_fields_set 区分「显式置 null 清空」与「未提交该字段」
        fields_set = validated.model_fields_set
        if "phone_mock" in fields_set:
            profile.phone_mock = validated.phone_mock
        if "bio" in fields_set:
            profile.bio = validated.bio

        await self.session.commit()
        await self.session.refresh(profile)
        return self._to_out(profile)
    async def admin_update_profile(
        self,
        user_id: uuid.UUID,
        payload: dict[str, Any],
        *,
        ip_address: str | None = None,
    ) -> ProfileOut:
        """管理端档案 PATCH（C-ADMIN-CONTRACT@1）：白名单字段写入，单次 commit。

        - 用户不存在或跨租户、目标用户无档案 → 404，且不做隐式建档。
        - `class_id` 指向本租户 `sim_classes` 之外的班级 → 422。
        - 审计行与档案更新在同一事务内提交，`ip_address` 由路由层从请求提取。
        """
        if not payload:
            raise AppError("请求体不能为空", code="VALIDATION_ERROR", http_status=422)
        if not isinstance(payload, dict):
            raise AppError("请求体必须为 JSON 对象", code="VALIDATION_ERROR", http_status=422)

        unknown = sorted(set(payload) - ADMIN_PROFILE_WRITABLE_FIELDS)
        if unknown:
            names = "、".join(unknown)
            raise AppError(
                f"字段 {names} 不在管理端档案可写白名单内",
                code="VALIDATION_ERROR",
                http_status=422,
            )

        try:
            validated = AdminProfileUpdate.model_validate(payload)
        except ValidationError as exc:
            raise AppError("参数校验失败", code="VALIDATION_ERROR", http_status=422) from exc

        fields_set = validated.model_fields_set
        if "has_disciplinary_penalty" in fields_set and validated.has_disciplinary_penalty is None:
            raise AppError(
                "has_disciplinary_penalty 不可置空", code="VALIDATION_ERROR", http_status=422
            )

        tenant_id = self.user.tenant_id
        target_user = (
            await self.session.execute(
                select(User).where(User.id == user_id, User.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if target_user is None:
            raise NotFoundError("用户不存在")

        profile = (
            await self.session.execute(
                select(PersonalProfile).where(
                    PersonalProfile.user_id == user_id,
                    PersonalProfile.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            raise NotFoundError("个人档案不存在")

        if validated.class_id is not None:
            class_exists = (
                await self.session.execute(
                    select(SimClass.id).where(
                        SimClass.id == validated.class_id, SimClass.tenant_id == tenant_id
                    )
                )
            ).scalar_one_or_none()
            if class_exists is None:
                raise AppError("目标班级不存在", code="VALIDATION_ERROR", http_status=422)

        for field in sorted(fields_set):
            setattr(profile, field, getattr(validated, field))

        await AuditService(self.session).log(
            actor_id=self.user.id,
            action="PERSONAL_PROFILE_ADMIN_UPDATE",
            target_type="personal_profile",
            target_id=str(profile.id),
            detail={"user_id": str(user_id), "fields": sorted(fields_set)},
            ip_address=ip_address,
        )
        await self.session.commit()
        await self.session.refresh(profile)
        return self._to_out(profile, user=target_user)