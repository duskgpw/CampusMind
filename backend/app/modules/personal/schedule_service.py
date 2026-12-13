"""个人日程服务与课程冲突检测（design.md C-PERSONAL-TASK@1；API_DESIGN.md §三.4）。

冲突算法（`ScheduleService.check_conflicts`）：

1. **已有日程**：同用户 ``status='active'`` 的日程，按半开区间重叠判定
   ``existing.start_at < new.end_at AND existing.end_at > new.start_at``，排除自身。
2. **课程表**：取与当前用户关联的 ``sim_courses``（学生经 ``personal_profiles.class_id``
   与 ``sim_course_enrollments``，教师经 ``teacher_id``），把课程按 ``weekday``+``start_time``/
   ``end_time`` 投影到日程覆盖的每个自然日，再与日程区间做同一重叠判定；
   ``semester`` 能解析为 ``YYYY-YYYY-1/2`` 时按学期日期范围过滤（秋 9/1~次年 1/20，春 2/20~7/15），
   无法解析的学期视为覆盖（保守不漏报）。
3. ``allow_conflict=false``（默认）命中即 409 ``SCHEDULE_CONFLICT``；``true`` 时落库并回显冲突清单。
4. ``ck_personal_schedules_time_range``（``end_at > start_at``）在写入前以 400 前置校验，
   避免把 DB CHECK 违例暴露为 500。
"""

import logging
import re
import uuid
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AppError, BadRequestError, NotFoundError
from app.models import (
    PersonalProfile,
    PersonalSchedule,
    PersonalTask,
    SimCourse,
    SimCourseEnrollment,
    User,
)
from app.modules.personal.task_service import TZ_SHANGHAI, ensure_aware

logger = logging.getLogger("app.personal.schedule")

# 规范枚举（大写）；存量与前端历史值经 SCHEDULE_TYPE_ALIASES 归一后再校验。
SCHEDULE_TYPES = frozenset({"STUDY", "TEACHING", "MEETING", "REMINDER", "OTHER"})
SCHEDULE_TYPE_ALIASES: dict[str, str] = {
    "STUDY": "STUDY",
    "STUDY_PLAN": "STUDY",
    "EXAM_REVIEW": "STUDY",
    "REVIEW": "STUDY",
    "TEACHING": "TEACHING",
    "COURSE": "TEACHING",
    "MEETING": "MEETING",
    "REMINDER": "REMINDER",
    "OTHER": "OTHER",
}
SCHEDULE_STATUSES = ("active", "completed", "cancelled")
_ACTIVE = "active"


def normalize_schedule_type(value: Any) -> Any:
    """把历史/前端取值归一为规范大写枚举；未知值原样返回交给 Literal 报 422。"""
    if not isinstance(value, str):
        return value
    key = value.strip().upper()
    return SCHEDULE_TYPE_ALIASES.get(key, key)


async def normalize_stored_schedule_types(
    session: AsyncSession, *, tenant_id: uuid.UUID | None = None
) -> int:
    """幂等清洗存量 personal_schedules.schedule_type，返回被更新的行数。

    Alembic 0006 使用等价 SQL；此处提供同一映射的 ORM 版本以便单测直接覆盖清洗逻辑。
    """
    grouped: dict[str, set[str]] = {canonical: {canonical.lower()} for canonical in SCHEDULE_TYPES}
    for alias, canonical in SCHEDULE_TYPE_ALIASES.items():
        grouped[canonical].add(alias.lower())

    updated = 0
    for canonical, aliases in grouped.items():
        conditions = [
            func.lower(PersonalSchedule.schedule_type).in_(sorted(aliases)),
            PersonalSchedule.schedule_type != canonical,
        ]
        if tenant_id is not None:
            conditions.append(PersonalSchedule.tenant_id == tenant_id)
        result = await session.execute(
            update(PersonalSchedule)
            .where(*conditions)
            .values(schedule_type=canonical)
            .execution_options(synchronize_session=False)
        )
        updated += int(result.rowcount or 0)
    if updated:
        await session.commit()
    return updated

_SEMESTER_RE = re.compile(r"^(\d{4})-(\d{4})-([12])$")
# 冲突检测单次覆盖的自然日上限（跨学期大区间无业务意义，同时防止循环膨胀）
MAX_CONFLICT_SCAN_DAYS = 62
_MAX_CONFLICTS_IN_MESSAGE = 3


class ScheduleConflictError(AppError):
    """日程与既有日程/课程冲突（409）。"""

    code = "SCHEDULE_CONFLICT"
    http_status = 409


# ---------------------------------------------------------------------------
# DTO
# ---------------------------------------------------------------------------


class ScheduleIn(BaseModel):
    schedule_type: Literal["STUDY", "TEACHING", "MEETING", "REMINDER", "OTHER"]
    title: str = Field(min_length=1, max_length=200)
    start_at: datetime
    end_at: datetime
    location: str | None = Field(default=None, max_length=128)
    notes: str | None = Field(default=None, max_length=4000)
    task_id: uuid.UUID | None = None
    allow_conflict: bool = False

    @field_validator("schedule_type", mode="before")
    @classmethod
    def _normalize_type(cls, value: Any) -> Any:
        return normalize_schedule_type(value)


class ScheduleUpdate(BaseModel):
    schedule_type: Literal["STUDY", "TEACHING", "MEETING", "REMINDER", "OTHER"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start_at: datetime | None = None
    end_at: datetime | None = None
    location: str | None = Field(default=None, max_length=128)
    notes: str | None = Field(default=None, max_length=4000)
    status: Literal["active", "completed", "cancelled"] | None = None
    allow_conflict: bool = False

    @field_validator("schedule_type", mode="before")
    @classmethod
    def _normalize_type(cls, value: Any) -> Any:
        return normalize_schedule_type(value)


class ConflictOut(BaseModel):
    kind: Literal["schedule", "course"]
    ref_id: uuid.UUID
    title: str
    start_at: datetime
    end_at: datetime
    detail: str | None = None


class ScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    task_id: uuid.UUID | None
    schedule_type: str
    title: str
    location: str | None
    start_at: datetime
    end_at: datetime
    status: str
    notes: str | None
    created_at: datetime
    updated_at: datetime
    conflicts: list[ConflictOut] = []

    @field_validator("schedule_type", mode="before")
    @classmethod
    def _normalize_type(cls, value: Any) -> Any:
        return normalize_schedule_type(value)


class CourseBlockOut(BaseModel):
    course_id: uuid.UUID
    course_code: str
    course_name: str
    semester: str
    weekday: int
    start_time: time
    end_time: time
    location: str | None
    teacher_id: uuid.UUID | None
    class_id: uuid.UUID | None


class ScheduleCalendarOut(BaseModel):
    """区间查询结果：个人日程 + 可选课程块（课表/授课表合并展示）。"""

    schedules: list[ScheduleOut]
    courses: list[CourseBlockOut] = []
    start_at: datetime
    end_at: datetime


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class ScheduleService:
    def __init__(self, session: AsyncSession, user: User) -> None:
        self.session = session
        self.user = user
        # 缓存归属键：rollback 会使 ORM 对象过期，事务后续操作不得再触碰 user 属性
        self.user_id = user.id
        self.tenant_id = user.tenant_id

    # ---------- 查询 ----------

    async def list_schedules(
        self,
        *,
        start_at: datetime | None,
        end_at: datetime | None,
        include_courses: bool = False,
    ) -> ScheduleCalendarOut:
        window_start, window_end = self._resolve_window(start_at, end_at)
        rows = (
            await self.session.execute(
                select(PersonalSchedule)
                .where(
                    PersonalSchedule.tenant_id == self.tenant_id,
                    PersonalSchedule.user_id == self.user_id,
                    PersonalSchedule.status == _ACTIVE,
                    PersonalSchedule.start_at < window_end,
                    PersonalSchedule.end_at > window_start,
                )
                .order_by(PersonalSchedule.start_at.asc())
            )
        ).scalars().all()
        courses: list[CourseBlockOut] = []
        if include_courses:
            courses = await self._course_blocks(window_start, window_end)
        return ScheduleCalendarOut(
            schedules=[ScheduleOut.model_validate(row) for row in rows],
            courses=courses,
            start_at=window_start,
            end_at=window_end,
        )

    async def create_schedule(self, payload: ScheduleIn) -> ScheduleOut:
        start_at = ensure_aware(payload.start_at)
        end_at = ensure_aware(payload.end_at)
        self._validate_range(start_at, end_at)
        if payload.task_id is not None:
            await self._assert_task_owned(payload.task_id)

        conflicts = await self.check_conflicts(start_at, end_at)
        if conflicts and not payload.allow_conflict:
            raise ScheduleConflictError(self._conflict_message(conflicts))

        schedule = PersonalSchedule(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            task_id=payload.task_id,
            schedule_type=payload.schedule_type,
            title=payload.title,
            location=payload.location,
            start_at=start_at,
            end_at=end_at,
            status=_ACTIVE,
            notes=payload.notes,
        )
        self.session.add(schedule)
        await self.session.commit()
        await self.session.refresh(schedule)
        out = ScheduleOut.model_validate(schedule)
        out.conflicts = conflicts
        return out

    async def update_schedule(self, schedule_id: uuid.UUID, payload: ScheduleUpdate) -> ScheduleOut:
        schedule = await self._get_owned(schedule_id, for_update=True)
        conflicts: list[ConflictOut] = []
        try:
            if schedule.status != _ACTIVE:
                raise BadRequestError("仅 active 日程可修改")

            changes = payload.model_dump(exclude_unset=True, exclude={"allow_conflict"})
            for field in ("start_at", "end_at", "status"):
                if field in changes and changes[field] is None:
                    raise BadRequestError(f"{field} 不可置空")
            for field, value in changes.items():
                setattr(schedule, field, value)
            schedule.start_at = ensure_aware(schedule.start_at)
            schedule.end_at = ensure_aware(schedule.end_at)
            self._validate_range(schedule.start_at, schedule.end_at)

            conflicts = await self.check_conflicts(
                schedule.start_at, schedule.end_at, exclude_schedule_id=schedule.id
            )
            if conflicts and not payload.allow_conflict:
                raise ScheduleConflictError(self._conflict_message(conflicts))

            await self.session.commit()
        except Exception:
            # FOR UPDATE 行锁在异常路径必须释放
            await self._rollback()
            raise
        await self.session.refresh(schedule)
        out = ScheduleOut.model_validate(schedule)
        out.conflicts = conflicts
        return out

    async def cancel_schedule(self, schedule_id: uuid.UUID) -> ScheduleOut:
        schedule = await self._get_owned(schedule_id, for_update=True)
        schedule.status = "cancelled"
        await self.session.commit()
        await self.session.refresh(schedule)
        return ScheduleOut.model_validate(schedule)

    # ---------- 冲突检测 ----------

    async def check_conflicts(
        self,
        start_at: datetime,
        end_at: datetime,
        *,
        exclude_schedule_id: uuid.UUID | None = None,
    ) -> list[ConflictOut]:
        """返回与个人日程和课程表的全部时段重叠项；空列表表示无冲突。"""
        conflicts: list[ConflictOut] = []
        conflicts.extend(await self._schedule_conflicts(start_at, end_at, exclude_schedule_id))
        conflicts.extend(await self._course_conflicts(start_at, end_at))
        conflicts.sort(key=lambda item: item.start_at)
        return conflicts

    async def _schedule_conflicts(
        self,
        start_at: datetime,
        end_at: datetime,
        exclude_schedule_id: uuid.UUID | None,
    ) -> list[ConflictOut]:
        conditions = [
            PersonalSchedule.tenant_id == self.tenant_id,
            PersonalSchedule.user_id == self.user_id,
            PersonalSchedule.status == _ACTIVE,
            PersonalSchedule.start_at < end_at,
            PersonalSchedule.end_at > start_at,
        ]
        if exclude_schedule_id is not None:
            conditions.append(PersonalSchedule.id != exclude_schedule_id)
        rows = (
            await self.session.execute(
                select(PersonalSchedule).where(*conditions).order_by(PersonalSchedule.start_at.asc())
            )
        ).scalars().all()
        return [
            ConflictOut(
                kind="schedule",
                ref_id=row.id,
                title=row.title,
                start_at=row.start_at,
                end_at=row.end_at,
                detail=row.location,
            )
            for row in rows
        ]

    async def _course_conflicts(self, start_at: datetime, end_at: datetime) -> list[ConflictOut]:
        courses = await self._related_courses()
        if not courses:
            return []

        by_weekday: dict[int, list[SimCourse]] = {}
        for course in courses:
            by_weekday.setdefault(course.weekday, []).append(course)

        conflicts: list[ConflictOut] = []
        first_day = start_at.date()
        last_day = end_at.date()
        day = first_day
        while day <= last_day:
            for course in by_weekday.get(day.isoweekday(), []):
                if not _semester_covers(course.semester, day):
                    continue
                course_start = datetime.combine(day, course.start_time, tzinfo=TZ_SHANGHAI)
                course_end = datetime.combine(day, course.end_time, tzinfo=TZ_SHANGHAI)
                if course_start < end_at and course_end > start_at:
                    conflicts.append(
                        ConflictOut(
                            kind="course",
                            ref_id=course.id,
                            title=course.course_name,
                            start_at=course_start,
                            end_at=course_end,
                            detail=course.location or course.semester,
                        )
                    )
            day += timedelta(days=1)
        return conflicts

    async def _related_courses(self) -> list[SimCourse]:
        """学生经班级归属/选课、教师经 teacher_id 关联的课程（跨班级选课同样参与冲突检测）。"""
        enrolled_course_ids = select(SimCourseEnrollment.course_id).where(
            SimCourseEnrollment.student_id == self.user_id,
            SimCourseEnrollment.tenant_id == self.tenant_id,
            SimCourseEnrollment.status == "enrolled",
        )
        class_ids = select(PersonalProfile.class_id).where(
            PersonalProfile.user_id == self.user_id,
            PersonalProfile.tenant_id == self.tenant_id,
            PersonalProfile.class_id.is_not(None),
        )
        stmt = (
            select(SimCourse)
            .where(
                SimCourse.tenant_id == self.tenant_id,
                or_(
                    SimCourse.teacher_id == self.user_id,
                    SimCourse.id.in_(enrolled_course_ids),
                    SimCourse.class_id.in_(class_ids),
                ),
            )
            .order_by(SimCourse.weekday.asc(), SimCourse.start_time.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def _course_blocks(self, start_at: datetime, end_at: datetime) -> list[CourseBlockOut]:
        courses = await self._related_courses()
        covered_days = {
            start_at.date() + timedelta(days=offset)
            for offset in range((end_at.date() - start_at.date()).days + 1)
        }
        weekdays = {day.isoweekday() for day in covered_days}
        return [
            CourseBlockOut(
                course_id=course.id,
                course_code=course.course_code,
                course_name=course.course_name,
                semester=course.semester,
                weekday=course.weekday,
                start_time=course.start_time,
                end_time=course.end_time,
                location=course.location,
                teacher_id=course.teacher_id,
                class_id=course.class_id,
            )
            for course in courses
            if course.weekday in weekdays
            and any(_semester_covers(course.semester, d) for d in covered_days)
        ]

    # ---------- 内部 ----------

    def _resolve_window(
        self, start_at: datetime | None, end_at: datetime | None
    ) -> tuple[datetime, datetime]:
        if start_at is None and end_at is None:
            now = datetime.now(TZ_SHANGHAI)
            return now, now + timedelta(days=7)
        if start_at is None or end_at is None:
            raise BadRequestError("start_at 与 end_at 必须同时提供")
        window_start = ensure_aware(start_at)
        window_end = ensure_aware(end_at)
        self._validate_range(window_start, window_end)
        return window_start, window_end

    @staticmethod
    def _validate_range(start_at: datetime, end_at: datetime) -> None:
        if end_at <= start_at:
            raise BadRequestError("end_at 必须晚于 start_at")
        if (end_at - start_at).days > MAX_CONFLICT_SCAN_DAYS:
            raise BadRequestError(f"日程时间区间不得超过 {MAX_CONFLICT_SCAN_DAYS} 天")

    async def _rollback(self) -> None:
        """异常路径回滚并刷新当前用户，保证同一 session 内后续调用不因过期对象失败。"""
        await self.session.rollback()
        try:
            await self.session.refresh(self.user)
        except Exception:  # user 可能已在并发事务中被移除，刷新失败不影响本次异常上抛
            logger.warning("refresh current user failed after rollback", exc_info=True)

    async def _get_owned(
        self, schedule_id: uuid.UUID, *, for_update: bool = False
    ) -> PersonalSchedule:
        stmt = (
            select(PersonalSchedule)
            .where(
                PersonalSchedule.id == schedule_id,
                PersonalSchedule.user_id == self.user_id,
                PersonalSchedule.tenant_id == self.tenant_id,
            )
            # 回滚后 identity map 中的对象已过期，强制以数据库值覆盖，避免异步下惰性刷新
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update()
        schedule = (await self.session.execute(stmt)).scalar_one_or_none()
        if schedule is None:
            raise NotFoundError("日程不存在")
        return schedule

    async def _assert_task_owned(self, task_id: uuid.UUID) -> None:
        stmt = select(PersonalTask.id).where(
            PersonalTask.id == task_id,
            PersonalTask.user_id == self.user_id,
            PersonalTask.tenant_id == self.tenant_id,
        )
        if (await self.session.execute(stmt)).scalar_one_or_none() is None:
            raise NotFoundError("关联任务不存在")

    @staticmethod
    def _conflict_message(conflicts: list[ConflictOut]) -> str:
        head = conflicts[:_MAX_CONFLICTS_IN_MESSAGE]
        # 冲突文案按业务口径 Asia/Shanghai 展示（DB 读回为 UTC-aware）
        parts = [
            f"{item.title}（{item.start_at.astimezone(TZ_SHANGHAI):%Y-%m-%d %H:%M}"
            f"~{item.end_at.astimezone(TZ_SHANGHAI):%H:%M}）"
            for item in head
        ]
        suffix = "" if len(conflicts) <= len(head) else f" 等 {len(conflicts)} 项"
        return "日程时段冲突：" + "、".join(parts) + suffix


def _semester_covers(semester: str, day: date) -> bool:
    """学期日期范围：``YYYY-YYYY-1`` 秋（9/1~次年 1/20），``YYYY-YYYY-2`` 春（2/20~7/15）。

    无法解析的学期视为覆盖（宁可多报冲突，不静默漏掉课程占用）。
    """
    match = _SEMESTER_RE.match(semester.strip())
    if not match:
        return True
    first_year, second_year, term = int(match.group(1)), int(match.group(2)), match.group(3)
    if term == "1":
        return date(first_year, 9, 1) <= day <= date(second_year, 1, 20)
    return date(second_year, 2, 20) <= day <= date(second_year, 7, 15)