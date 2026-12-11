"""个人档案服务（V1.1_API_DESIGN.md §三.1、C-PERSONAL-PROFILE@1）。

字段归属（G-10）：`phone_mock`/`bio` 为本人可写；`student_or_staff_no`/`college`/`major`/
`grade`/`class_id`/`title`/`role` 为管理员专写字段，本人 PATCH 命中即 403（B-06：不做
静默忽略、不降级为 422）；白名单外的其余字段统一 422 VALIDATION_ERROR。
写操作单次 commit（RFC-002）。
"""

import logging
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AppError, ForbiddenError, NotFoundError
from app.models import User
from app.modules.personal.models import PersonalProfile
from app.modules.personal.schemas import ProfileOut, ProfileSelfUpdate

logger = logging.getLogger("app.personal.profile")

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

    def _to_out(self, profile: PersonalProfile) -> ProfileOut:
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
            email=self.user.email,
            display_name=self.user.display_name,
            role=self.user.role,
            status=self.user.status,
            is_active=self.user.status == "ACTIVE",
            created_at=profile.created_at,
            updated_at=profile.updated_at,
        )

    async def get_profile(self) -> ProfileOut:
        return self._to_out(await self._load_profile())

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

        profile = await self._load_profile()
        # model_fields_set 区分「显式置 null 清空」与「未提交该字段」
        fields_set = validated.model_fields_set
        if "phone_mock" in fields_set:
            profile.phone_mock = validated.phone_mock
        if "bio" in fields_set:
            profile.bio = validated.bio

        await self.session.commit()
        await self.session.refresh(profile)
        return self._to_out(profile)