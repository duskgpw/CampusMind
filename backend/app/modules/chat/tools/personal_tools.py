"""学生/教师个人业务工具（T3，C-TOOL-DEF@1）。

## 两段式写工具

- **对话期 handler**（``kind="write"``）：只产出 ``{action_type, payload, title, preview}``
  草案，**不写任何业务表**；身份字段（``user_id``/``tenant_id``）由运行时上下文注入 payload，
  客户端传入的身份/归属参数一律丢弃。
- **confirm 期** ``*_in_tx(session, payload) -> dict``：由 ``ToolTransactionExecutor``
  在独立事务内调用，**只 ``flush()`` 不 ``commit()``**，返回业务主键与单号。返回结构：

  ``{action_type, business_table, business_id, business_ids, business_no,
  duplicate, verification, result}``

  执行器据此做同事务与提交后回查（C-UOW@1），并把 ``task_id`` 回填到 ``business_*``
  的弱关联列（``*_in_tx`` 只收到 session + payload，拿不到 task_id）。

## 幂等

``*_in_tx`` 内用 ``personal.task_service.build_canonical_payload_hash`` 重算业务幂等键，
与任务的 ``idempotency_key`` 同口径；业务表以
``INSERT ... ON CONFLICT DO NOTHING RETURNING id`` 兜底，命中既有行返回
``duplicate=true`` + 首次单号（REQ-ID-01）。

## 只读草稿

``generate_class_notice`` 是只读草稿生成（``kind="read"``、无 ``action_type``），
不登记确认动作，也不产生任何业务行。
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SessionLocal
from app.core.redis import get_redis
from app.models import (
    BusinessApplication,
    BusinessAssignment,
    BusinessAssignmentSubmission,
    BusinessNotification,
    BusinessNotificationRecipient,
    BusinessRepairOrder,
    PersonalProfile,
    PersonalSchedule,
    PersonalTask,
    SimClass,
    SimCourse,
    SimCourseEnrollment,
    SimExam,
    SimGrade,
    User,
)
from app.modules.chat.tools.registry import (
    TOOL_REGISTRY,
    ToolDefinition,
    ToolRegistry,
    register_confirmable_action_types,
)
from app.modules.personal.task_service import (
    PRIORITIES,
    TASK_CATEGORIES,
    TZ_SHANGHAI,
    build_canonical_payload_hash,
    ensure_aware,
)

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

ROLE_STUDENT = "STUDENT"
ROLE_TEACHER = "TEACHER"

# action_type 与 API 契约（V1.1_API_DESIGN.md §2.7 / §四.3）对齐：报修沿用在
# task_service 白名单与四个转发端点中已登记的 ``create_repair_request``。
ACTION_STUDY_PLAN = "create_study_plan"
ACTION_PERSONAL_TASK = "create_personal_task"
ACTION_TEACHING_TASK = "create_teaching_task"
ACTION_CLASS_NOTICE = "publish_class_notice"
ACTION_REPAIR_REQUEST = "create_repair_request"
ACTION_SCHOLARSHIP = "apply_scholarship"

WRITE_ACTION_TYPES: tuple[str, ...] = (
    ACTION_STUDY_PLAN,
    ACTION_PERSONAL_TASK,
    ACTION_TEACHING_TASK,
    ACTION_CLASS_NOTICE,
    ACTION_REPAIR_REQUEST,
    ACTION_SCHOLARSHIP,
)

FORBIDDEN: dict[str, str] = {"error": "FORBIDDEN"}

NOTICE_CLASS_NOTICE = "CLASS_NOTICE"
NOTICE_ASSIGNMENT_REMINDER = "ASSIGNMENT_REMINDER"
NOTICE_TYPES = frozenset({NOTICE_CLASS_NOTICE, NOTICE_ASSIGNMENT_REMINDER})

# 发布旁路字段一律不接受（S-03：删除 publish_immediately / confirmed / auto_execute）
BYPASS_PARAM_KEYS = frozenset(
    {"publish_immediately", "confirmed", "auto_execute", "force", "skip_confirmation"}
)
# 身份/归属参数由运行时注入，LLM 入参一律丢弃（REQ-TR-01 纵深防御）
IDENTITY_PARAM_KEYS = frozenset({"user_id", "owner_id", "student_id", "teacher_id", "tenant_id"})

MAX_STUDY_PLAN_ITEMS = 20
MAX_LIST_ROWS = 50
MAX_TITLE_CHARS = 200
MAX_CONTENT_CHARS = 4000
MAX_DESCRIPTION_CHARS = 2000
REPAIR_NO_RETRIES = 3
REPAIR_SEQ_TTL_SECONDS = 2 * 24 * 3600
ORDER_NO_LIKE_TEMPLATE = "RP-{date}-%"


class _Forbidden(Exception):
    """角色/归属不符；读取路径转 ``{"error": "FORBIDDEN"}``，写事务内转 ``PermissionError``。"""


class _InvalidArgument(ValueError):
    """工具入参非法；读取路径转 ``{"error": "INVALID_ARGUMENT"}``，in_tx 路径按 ValueError 上抛。"""


# ---------------------------------------------------------------------------
# 上下文 / 身份 / 会话
# ---------------------------------------------------------------------------


def _ctx_get(ctx: Any, key: str) -> Any:
    if ctx is None:
        return None
    if isinstance(ctx, Mapping):
        return ctx.get(key)
    return getattr(ctx, key, None)


def _as_uuid(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if value is None:
        return None
    try:
        return uuid.UUID(str(value).strip())
    except (ValueError, AttributeError, TypeError):
        return None


def _identity(ctx: Any) -> tuple[uuid.UUID, uuid.UUID] | None:
    """解析 ``(tenant_id, user_id)``；身份只来自运行时上下文（``ctx.user`` 或平铺字段）。"""
    user = _ctx_get(ctx, "user")
    user_id = _as_uuid(_ctx_get(ctx, "user_id")) or _as_uuid(_ctx_get(user, "id"))
    tenant_id = (
        _as_uuid(_ctx_get(ctx, "tenant_id"))
        or _as_uuid(_ctx_get(user, "tenant_id"))
        or _as_uuid(_ctx_get(_ctx_get(user, "tenant"), "id"))
    )
    if user_id is None or tenant_id is None:
        return None
    return tenant_id, user_id


@asynccontextmanager
async def _session_scope(ctx: Any):
    """优先复用 runtime 提供的 session；未提供时开独立只读 session（不 commit）。"""
    session = _ctx_get(ctx, "session")
    if session is not None and hasattr(session, "execute"):
        yield session
        return
    factory = _ctx_get(ctx, "session_factory") or SessionLocal
    async with factory() as own_session:
        yield own_session


def _params(params: Any) -> dict[str, Any]:
    clean = dict(params) if isinstance(params, Mapping) else {}
    for key in IDENTITY_PARAM_KEYS:
        clean.pop(key, None)
    for key in BYPASS_PARAM_KEYS:
        clean.pop(key, None)
    return clean


async def _actor_role(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    profile: PersonalProfile | None = None,
) -> str:
    """角色口径：档案 ``profile_type`` 优先，回落 ``users.role``。"""
    if profile is None:
        profile = await _get_profile(session, tenant_id, user_id)
    if profile is not None and profile.profile_type:
        return profile.profile_type.strip().upper()
    role = await session.scalar(
        select(User.role).where(User.id == user_id, User.tenant_id == tenant_id)
    )
    return (role or "").strip().upper()


async def _require_role(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    allowed: tuple[str, ...],
    *,
    profile: PersonalProfile | None = None,
) -> str:
    role = await _actor_role(session, tenant_id, user_id, profile=profile)
    if role not in allowed:
        raise _Forbidden(f"角色 {role or 'UNKNOWN'} 不在 {allowed} 内")
    return role


async def _require_user_role(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, allowed: tuple[str, ...]
) -> None:
    """in_tx 路径的角色校验（无 ctx，直接读 users.role）。"""
    role = (
        await session.scalar(
            select(User.role).where(User.id == user_id, User.tenant_id == tenant_id)
        )
        or ""
    ).strip().upper()
    if role not in allowed:
        raise PermissionError(f"TOOL_PERMISSION_DENIED: role={role or 'UNKNOWN'}")


# ---------------------------------------------------------------------------
# 序列化 / 入参工具
# ---------------------------------------------------------------------------


def _iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _float(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _clip(value: Any, limit: int) -> str:
    text_value = "" if value is None else str(value).strip()
    return text_value[:limit]


def _require_text(value: Any, field: str, limit: int) -> str:
    cleaned = _clip(value, limit)
    if not cleaned:
        raise _InvalidArgument(f"{field} 不能为空")
    return cleaned


def _parse_dt(value: Any, field: str) -> datetime:
    if isinstance(value, datetime):
        return ensure_aware(value)
    if isinstance(value, date):
        return ensure_aware(datetime(value.year, value.month, value.day))
    if isinstance(value, str) and value.strip():
        raw = value.strip().replace("Z", "+00:00")
        try:
            return ensure_aware(datetime.fromisoformat(raw))
        except ValueError as exc:
            raise _InvalidArgument(f"{field} 不是合法的 ISO 时间：{value}") from exc
    raise _InvalidArgument(f"{field} 必须为 ISO 时间字符串")


def _optional_int(params: Mapping[str, Any], key: str, default: int, low: int, high: int) -> int:
    raw = params.get(key)
    if raw is None or raw == "":
        return default
    try:
        parsed = int(raw)
    except (TypeError, ValueError) as exc:
        raise _InvalidArgument(f"{key} 必须为整数") from exc
    return max(low, min(high, parsed))


def _optional_bool(params: Mapping[str, Any], key: str, default: bool) -> bool:
    raw = params.get(key)
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "y"}


def _identity_fields(tenant_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, str]:
    return {"tenant_id": str(tenant_id), "user_id": str(user_id)}


def _payload_ids(payload: Mapping[str, Any]) -> tuple[uuid.UUID, uuid.UUID]:
    tenant_id = _as_uuid(payload.get("tenant_id"))
    user_id = _as_uuid(payload.get("user_id"))
    if tenant_id is None or user_id is None:
        raise ValueError("pending_action_payload 缺少 tenant_id/user_id")
    return tenant_id, user_id


def _business_idempotency_key(
    action_type: str, tenant_id: uuid.UUID, user_id: uuid.UUID, payload: Mapping[str, Any]
) -> str:
    """与 ``personal.task_service`` 同口径（任务的 idempotency_key 由同一函数生成）。"""
    business_fields = {str(key): value for key, value in payload.items() if key != "idempotency_key"}
    return build_canonical_payload_hash(
        action_type, tenant_id=tenant_id, user_id=user_id, business_fields=business_fields
    )


def _draft_result(
    action_type: str, payload: dict[str, Any], title: str, preview: str
) -> dict[str, Any]:
    return {
        "action_type": action_type,
        "payload": payload,
        "title": _clip(title, MAX_TITLE_CHARS),
        "preview": _clip(preview, MAX_CONTENT_CHARS),
    }


def _in_tx_result(
    action_type: str,
    business_table: str,
    business_ids: list[str],
    *,
    business_no: str | None = None,
    duplicate: bool = False,
    result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "action_type": action_type,
        "business_table": business_table,
        "business_id": business_ids[0] if business_ids else None,
        "business_ids": business_ids,
        "business_no": business_no,
        "duplicate": duplicate,
        "verification": {"table": business_table, "count": len(business_ids)},
        "result": result or {},
    }
    return payload


def _profile_out(profile: PersonalProfile) -> dict[str, Any]:
    return {
        "profile_type": profile.profile_type,
        "full_name": profile.full_name,
        "student_or_staff_no": profile.student_or_staff_no,
        "college": profile.college,
        "major": profile.major,
        "grade": profile.grade,
        "class_id": str(profile.class_id) if profile.class_id else None,
        "class_name": profile.class_name,
        "dorm_building": profile.dorm_building,
        "dorm_room": profile.dorm_room,
        "title": profile.title,
        "office_location": profile.office_location,
        "teaching_courses": list(profile.teaching_courses or []),
        "has_disciplinary_penalty": profile.has_disciplinary_penalty,
        "phone_mock": profile.phone_mock,
        "is_mock_data": profile.is_mock_data,
    }


def _course_out(course: SimCourse) -> dict[str, Any]:
    return {
        "course_id": str(course.id),
        "course_code": course.course_code,
        "course_name": course.course_name,
        "semester": course.semester,
        "weekday": course.weekday,
        "start_time": course.start_time.isoformat(),
        "end_time": course.end_time.isoformat(),
        "location": course.location,
        "credits": _float(course.credits),
        "class_id": str(course.class_id) if course.class_id else None,
    }


async def _get_profile(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> PersonalProfile | None:
    return await session.scalar(
        select(PersonalProfile).where(
            PersonalProfile.tenant_id == tenant_id,
            PersonalProfile.user_id == user_id,
        )
    )


# ---------------------------------------------------------------------------
# READ / 草案装饰器
# ---------------------------------------------------------------------------


def _read_tool(allowed_roles: tuple[str, ...]):
    """身份绑定 + 角色校验 + 统一错误出口；身份缺失同样视为 FORBIDDEN。"""

    def decorate(func):
        async def handler(ctx: Any = None, params: Any = None) -> dict[str, Any]:
            identity = _identity(ctx)
            if identity is None:
                return dict(FORBIDDEN)
            tenant_id, user_id = identity
            try:
                async with _session_scope(ctx) as session:
                    await _require_role(session, tenant_id, user_id, allowed_roles)
                    return await func(session, tenant_id, user_id, _params(params))
            except _Forbidden:
                return dict(FORBIDDEN)
            except _InvalidArgument as exc:
                return {"error": "INVALID_ARGUMENT", "message": str(exc)}
            except Exception as exc:  # 单工具失败不拖垮整轮工具循环
                return {"error": "TOOL_ERROR", "message": type(exc).__name__}

        handler.__name__ = func.__name__
        handler.__doc__ = func.__doc__
        return handler

    return decorate


def _draft_tool(allowed_roles: tuple[str, ...]):
    """写工具草案入口：只读校验 + 返回草案，绝不写业务表。"""

    def decorate(func):
        async def handler(ctx: Any = None, params: Any = None) -> dict[str, Any]:
            identity = _identity(ctx)
            if identity is None:
                return dict(FORBIDDEN)
            tenant_id, user_id = identity
            try:
                async with _session_scope(ctx) as session:
                    await _require_role(session, tenant_id, user_id, allowed_roles)
                    return await func(session, tenant_id, user_id, _params(params))
            except _Forbidden:
                return dict(FORBIDDEN)
            except _InvalidArgument as exc:
                return {"error": "INVALID_ARGUMENT", "message": str(exc)}
            except Exception as exc:
                return {"error": "TOOL_ERROR", "message": type(exc).__name__}

        handler.__name__ = func.__name__
        handler.__doc__ = func.__doc__
        return handler

    return decorate


# ---------------------------------------------------------------------------
# READ：学生
# ---------------------------------------------------------------------------


@_read_tool((ROLE_STUDENT,))
async def get_student_profile(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """查询当前学生本人的模拟档案。"""
    profile = await _get_profile(session, tenant_id, user_id)
    if profile is None or (profile.profile_type or "").upper() != ROLE_STUDENT:
        return {"error": "NOT_FOUND", "message": "未找到学生模拟档案"}
    return {"profile": _profile_out(profile)}


@_read_tool((ROLE_STUDENT,))
async def get_student_schedule(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """查询本人课表（模拟选课）与未来个人日程。"""
    days = _optional_int(params, "days", 7, 1, 30)
    include_personal = _optional_bool(params, "include_personal", True)
    semester = _clip(params.get("semester"), 32) or None

    stmt = (
        select(SimCourse)
        .join(
            SimCourseEnrollment,
            and_(
                SimCourseEnrollment.course_id == SimCourse.id,
                SimCourseEnrollment.student_id == user_id,
                SimCourseEnrollment.status == "enrolled",
            ),
        )
        .where(SimCourse.tenant_id == tenant_id)
        .order_by(SimCourse.weekday, SimCourse.start_time)
        .limit(MAX_LIST_ROWS)
    )
    if semester:
        stmt = stmt.where(SimCourse.semester == semester)
    courses = (await session.execute(stmt)).scalars().all()

    schedules: list[dict[str, Any]] = []
    if include_personal:
        now = datetime.now(TZ_SHANGHAI)
        rows = (
            await session.execute(
                select(PersonalSchedule)
                .where(
                    PersonalSchedule.tenant_id == tenant_id,
                    PersonalSchedule.user_id == user_id,
                    PersonalSchedule.status == "active",
                    PersonalSchedule.end_at >= now,
                    PersonalSchedule.start_at <= now + timedelta(days=days),
                )
                .order_by(PersonalSchedule.start_at)
                .limit(MAX_LIST_ROWS)
            )
        ).scalars().all()
        schedules = [
            {
                "schedule_id": str(row.id),
                "schedule_type": row.schedule_type,
                "title": row.title,
                "location": row.location,
                "start_at": _iso(row.start_at),
                "end_at": _iso(row.end_at),
                "notes": row.notes,
            }
            for row in rows
        ]

    return {
        "semester": semester,
        "courses": [_course_out(course) for course in courses],
        "personal_schedules": schedules,
        "is_mock_data": True,
    }


@_read_tool((ROLE_STUDENT,))
async def get_exam_schedule(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """查询本人选课对应的模拟考试安排。"""
    days = _optional_int(params, "days", 60, 1, 180)
    include_past = _optional_bool(params, "include_past", False)

    today = datetime.now(TZ_SHANGHAI).date()
    stmt = (
        select(SimExam, SimCourse)
        .join(SimCourse, SimCourse.id == SimExam.course_id)
        .join(
            SimCourseEnrollment,
            and_(
                SimCourseEnrollment.course_id == SimCourse.id,
                SimCourseEnrollment.student_id == user_id,
                SimCourseEnrollment.status == "enrolled",
            ),
        )
        .where(SimExam.tenant_id == tenant_id)
        .order_by(SimExam.exam_date, SimExam.start_time)
        .limit(MAX_LIST_ROWS)
    )
    if not include_past:
        stmt = stmt.where(SimExam.exam_date >= today)
    stmt = stmt.where(SimExam.exam_date <= today + timedelta(days=days))

    exams = [
        {
            "exam_id": str(exam.id),
            "exam_name": exam.exam_name,
            "course_name": course.course_name,
            "course_code": course.course_code,
            "exam_date": _iso(exam.exam_date),
            "start_time": exam.start_time.isoformat(),
            "end_time": exam.end_time.isoformat(),
            "location": exam.location,
            "seat_rule": exam.seat_rule,
        }
        for exam, course in (await session.execute(stmt)).all()
    ]
    return {"exams": exams, "is_mock_data": True}


# ---------------------------------------------------------------------------
# READ：教师
# ---------------------------------------------------------------------------


@_read_tool((ROLE_TEACHER,))
async def get_teacher_profile(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """查询当前教师本人的模拟档案。"""
    profile = await _get_profile(session, tenant_id, user_id)
    if profile is None or (profile.profile_type or "").upper() != ROLE_TEACHER:
        return {"error": "NOT_FOUND", "message": "未找到教师模拟档案"}
    return {"profile": _profile_out(profile)}


@_read_tool((ROLE_TEACHER,))
async def get_teaching_schedule(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """查询本人授课安排（sim_courses.teacher_id）与班主任班级。"""
    semester = _clip(params.get("semester"), 32) or None
    include_head_classes = _optional_bool(params, "include_head_classes", True)

    stmt = (
        select(SimCourse)
        .where(SimCourse.tenant_id == tenant_id, SimCourse.teacher_id == user_id)
        .order_by(SimCourse.weekday, SimCourse.start_time)
        .limit(MAX_LIST_ROWS)
    )
    if semester:
        stmt = stmt.where(SimCourse.semester == semester)
    courses = (await session.execute(stmt)).scalars().all()

    classes: list[dict[str, Any]] = []
    if include_head_classes:
        rows = (
            await session.execute(
                select(SimClass)
                .where(SimClass.tenant_id == tenant_id, SimClass.head_teacher_id == user_id)
                .order_by(SimClass.class_code)
                .limit(MAX_LIST_ROWS)
            )
        ).scalars().all()
        classes = [
            {
                "class_id": str(row.id),
                "class_code": row.class_code,
                "class_name": row.class_name,
                "student_count": row.student_count,
            }
            for row in rows
        ]

    return {
        "semester": semester,
        "courses": [_course_out(course) for course in courses],
        "head_classes": classes,
        "is_mock_data": True,
    }


async def _teacher_class_ids(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> set[uuid.UUID]:
    """教师可访问班级：班主任班级 ∪ 本人的授课班级。"""
    head_ids = (
        await session.execute(
            select(SimClass.id).where(
                SimClass.tenant_id == tenant_id, SimClass.head_teacher_id == user_id
            )
        )
    ).scalars().all()
    taught_ids = (
        await session.execute(
            select(SimCourse.class_id).where(
                SimCourse.tenant_id == tenant_id,
                SimCourse.teacher_id == user_id,
                SimCourse.class_id.is_not(None),
            )
        )
    ).scalars().all()
    return {cid for cid in (*head_ids, *taught_ids) if cid is not None}


async def _class_roster(
    session: AsyncSession, tenant_id: uuid.UUID, class_id: uuid.UUID
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(PersonalProfile)
            .where(
                PersonalProfile.tenant_id == tenant_id,
                PersonalProfile.class_id == class_id,
                PersonalProfile.profile_type == ROLE_STUDENT,
            )
            .order_by(PersonalProfile.full_name)
            .limit(MAX_LIST_ROWS * 4)
        )
    ).scalars().all()
    return [
        {
            "student_id": str(row.user_id),
            "full_name": row.full_name,
            "student_or_staff_no": row.student_or_staff_no,
            "class_name": row.class_name,
        }
        for row in rows
    ]


async def _teacher_class_information(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    class_id: uuid.UUID,
    *,
    include_roster: bool,
) -> dict[str, Any]:
    allowed_ids = await _teacher_class_ids(session, tenant_id, user_id)
    if class_id not in allowed_ids:
        raise _Forbidden("班级不属于当前教师的班主任或授课范围")

    sim_class = await session.scalar(
        select(SimClass).where(SimClass.tenant_id == tenant_id, SimClass.id == class_id)
    )
    if sim_class is None:
        return {"error": "NOT_FOUND", "message": "班级不存在"}

    courses = (
        await session.execute(
            select(SimCourse)
            .where(
                SimCourse.tenant_id == tenant_id,
                SimCourse.class_id == class_id,
                SimCourse.teacher_id == user_id,
            )
            .order_by(SimCourse.weekday, SimCourse.start_time)
            .limit(MAX_LIST_ROWS)
        )
    ).scalars().all()

    assignments = (
        await session.execute(
            select(BusinessAssignment)
            .where(
                BusinessAssignment.tenant_id == tenant_id,
                BusinessAssignment.class_id == class_id,
                BusinessAssignment.teacher_id == user_id,
            )
            .order_by(BusinessAssignment.due_at.desc().nullslast())
            .limit(MAX_LIST_ROWS)
        )
    ).scalars().all()

    pending_map: dict[uuid.UUID, int] = {}
    if assignments:
        rows = (
            await session.execute(
                select(
                    BusinessAssignmentSubmission.assignment_id,
                    func.count(BusinessAssignmentSubmission.id),
                )
                .where(
                    BusinessAssignmentSubmission.tenant_id == tenant_id,
                    BusinessAssignmentSubmission.assignment_id.in_(
                        [row.id for row in assignments]
                    ),
                    BusinessAssignmentSubmission.submission_status.in_(("missing", "late")),
                )
                .group_by(BusinessAssignmentSubmission.assignment_id)
            )
        ).all()
        pending_map = {assignment_id: int(count) for assignment_id, count in rows}

    detail: dict[str, Any] = {
        "class": {
            "class_id": str(sim_class.id),
            "class_code": sim_class.class_code,
            "class_name": sim_class.class_name,
            "college": sim_class.college,
            "major": sim_class.major,
            "grade": sim_class.grade,
            "student_count": sim_class.student_count,
            "is_head_teacher": sim_class.head_teacher_id == user_id,
        },
        "courses": [_course_out(course) for course in courses],
        "assignments": [
            {
                "assignment_id": str(row.id),
                "title": row.title,
                "status": row.status,
                "due_at": _iso(row.due_at),
                "pending_students": pending_map.get(row.id, 0),
            }
            for row in assignments
        ],
    }
    if include_roster:
        detail["roster"] = await _class_roster(session, tenant_id, class_id)
    return detail


@_read_tool((ROLE_TEACHER,))
async def get_class_information(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """查询本人任职班级的名单、课程与作业未交统计（不可跨班级越权）。"""
    include_roster = _optional_bool(params, "include_roster", True)
    class_id = _as_uuid(params.get("class_id"))

    if class_id is not None:
        detail = await _teacher_class_information(
            session, tenant_id, user_id, class_id, include_roster=include_roster
        )
        if "error" not in detail:
            detail["is_mock_data"] = True
        return detail

    allowed_ids = await _teacher_class_ids(session, tenant_id, user_id)
    if not allowed_ids:
        return {"classes": [], "is_mock_data": True}
    rows = (
        await session.execute(
            select(SimClass)
            .where(SimClass.tenant_id == tenant_id, SimClass.id.in_(allowed_ids))
            .order_by(SimClass.class_code)
            .limit(MAX_LIST_ROWS)
        )
    ).scalars().all()
    return {
        "classes": [
            {
                "class_id": str(row.id),
                "class_code": row.class_code,
                "class_name": row.class_name,
                "student_count": row.student_count,
                "is_head_teacher": row.head_teacher_id == user_id,
            }
            for row in rows
        ],
        "is_mock_data": True,
    }


# ---------------------------------------------------------------------------
# 通知收件规则（READ 草稿与 in_tx 共用）
# ---------------------------------------------------------------------------


async def _notice_recipients(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    notice_type: str,
    class_id: uuid.UUID | None,
    assignment_id: uuid.UUID | None,
) -> list[uuid.UUID]:
    """收件规则（B-05b）：CLASS_NOTICE=全班；ASSIGNMENT_REMINDER=missing/late。"""
    if notice_type == NOTICE_CLASS_NOTICE:
        if class_id is None:
            raise _InvalidArgument("CLASS_NOTICE 需要 target_class_id")
        rows = (
            await session.execute(
                select(PersonalProfile.user_id).where(
                    PersonalProfile.tenant_id == tenant_id,
                    PersonalProfile.class_id == class_id,
                    PersonalProfile.profile_type == ROLE_STUDENT,
                )
            )
        ).scalars().all()
    else:
        if assignment_id is None:
            raise _InvalidArgument("ASSIGNMENT_REMINDER 需要 assignment_id")
        rows = (
            await session.execute(
                select(BusinessAssignmentSubmission.student_id).where(
                    BusinessAssignmentSubmission.tenant_id == tenant_id,
                    BusinessAssignmentSubmission.assignment_id == assignment_id,
                    BusinessAssignmentSubmission.submission_status.in_(("missing", "late")),
                )
            )
        ).scalars().all()
    return sorted(set(rows), key=str)


async def _resolve_notice_target(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    params: Mapping[str, Any],
) -> tuple[str, uuid.UUID | None, uuid.UUID | None, dict[str, Any]]:
    """校验通知归属并返回 ``(notice_type, class_id, assignment_id, 上下文摘要)``。"""
    notice_type = _clip(params.get("notice_type"), 32).upper() or NOTICE_CLASS_NOTICE
    if notice_type not in NOTICE_TYPES:
        raise _InvalidArgument(f"notice_type 仅支持 {sorted(NOTICE_TYPES)}")

    allowed_ids = await _teacher_class_ids(session, tenant_id, user_id)
    class_id = _as_uuid(params.get("target_class_id")) or _as_uuid(params.get("class_id"))
    assignment_id = _as_uuid(params.get("assignment_id"))
    context: dict[str, Any] = {"notice_type": notice_type}

    if notice_type == NOTICE_CLASS_NOTICE:
        if class_id is None:
            head_ids = (
                await session.execute(
                    select(SimClass.id).where(
                        SimClass.tenant_id == tenant_id, SimClass.head_teacher_id == user_id
                    )
                )
            ).scalars().all()
            class_id = (
                head_ids[0] if head_ids else (next(iter(allowed_ids)) if allowed_ids else None)
            )
        if class_id is None:
            raise _Forbidden("当前教师没有可发布的班级")
        if class_id not in allowed_ids:
            raise _Forbidden("目标班级不在当前教师任职范围内")
        sim_class = await session.scalar(
            select(SimClass).where(SimClass.tenant_id == tenant_id, SimClass.id == class_id)
        )
        if sim_class is None:
            raise _InvalidArgument("目标班级不存在")
        context["class_name"] = sim_class.class_name
    else:
        if assignment_id is None:
            raise _InvalidArgument("ASSIGNMENT_REMINDER 需要 assignment_id")
        assignment = await session.scalar(
            select(BusinessAssignment).where(
                BusinessAssignment.tenant_id == tenant_id,
                BusinessAssignment.id == assignment_id,
                BusinessAssignment.teacher_id == user_id,
            )
        )
        if assignment is None:
            raise _Forbidden("作业不存在或不属于当前教师")
        class_id = assignment.class_id
        if class_id is not None and class_id not in allowed_ids:
            raise _Forbidden("作业所属班级不在当前教师任职范围内")
        context["assignment_title"] = assignment.title

    recipients = await _notice_recipients(
        session, tenant_id, notice_type=notice_type, class_id=class_id, assignment_id=assignment_id
    )
    context["recipient_count"] = len(recipients)
    return notice_type, class_id, assignment_id, context


@_read_tool((ROLE_TEACHER,))
async def generate_class_notice(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """生成班级通知草稿文本（只读；发布必须走 publish_class_notice 确认链）。"""
    notice_type, class_id, assignment_id, context = await _resolve_notice_target(
        session, tenant_id, user_id, params
    )
    title = _clip(params.get("title"), MAX_TITLE_CHARS) or (
        f"{context.get('class_name', '班级')}课程通知"
        if notice_type == NOTICE_CLASS_NOTICE
        else f"关于《{context.get('assignment_title', '作业')}》的提交提醒"
    )
    tone = _clip(params.get("tone"), 32)
    body_hint = _clip(params.get("notice_content") or params.get("hint"), 500)

    if notice_type == NOTICE_CLASS_NOTICE:
        content = (
            f"【模拟班级通知】{context.get('class_name', '本班')}通知：{title}。"
            f"{body_hint or '请同学们按时参加并按通知要求完成准备。'}"
            f"本通知为校园模拟数据，收件人 {context['recipient_count']} 人。"
        )
    else:
        content = (
            f"【模拟作业提醒】《{context.get('assignment_title', '作业')}》仍有 "
            f"{context['recipient_count']} 位同学未按时提交，请尽快补交。{body_hint}"
        )
    if tone:
        content = f"{content}（语气：{tone}）"

    return {
        "draft": {
            "notice_type": notice_type,
            "target_class_id": str(class_id) if class_id else None,
            "assignment_id": str(assignment_id) if assignment_id else None,
            "title": _clip(title, MAX_TITLE_CHARS),
            "content": _clip(content, MAX_CONTENT_CHARS),
            "recipient_count": context["recipient_count"],
        },
        "note": "草稿仅供预览；发布需用户确认（publish_class_notice + 任务 confirm）",
    }


# ---------------------------------------------------------------------------
# WRITE：对话期草案（不落任何业务表）
# ---------------------------------------------------------------------------


@_draft_tool((ROLE_STUDENT,))
async def create_study_plan(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """生成学习计划草案：plan_items 为 [{start_at, end_at, description}]。"""
    title = _require_text(params.get("title"), "title", MAX_TITLE_CHARS)
    raw_items = params.get("plan_items")
    if not isinstance(raw_items, list) or not raw_items:
        raise _InvalidArgument("plan_items 必须为非空数组")
    if len(raw_items) > MAX_STUDY_PLAN_ITEMS:
        raise _InvalidArgument(f"plan_items 最多 {MAX_STUDY_PLAN_ITEMS} 条")

    plan_items: list[dict[str, str]] = []
    for index, item in enumerate(raw_items, start=1):
        if not isinstance(item, Mapping):
            raise _InvalidArgument(f"plan_items[{index}] 必须为对象")
        start_at = _parse_dt(item.get("start_at"), f"plan_items[{index}].start_at")
        end_at = _parse_dt(item.get("end_at"), f"plan_items[{index}].end_at")
        if end_at <= start_at:
            raise _InvalidArgument(f"plan_items[{index}] 的 end_at 必须晚于 start_at")
        plan_items.append(
            {
                "start_at": _iso(start_at) or "",
                "end_at": _iso(end_at) or "",
                "description": _clip(item.get("description") or title, 200),
            }
        )

    payload = {
        "title": title,
        "plan_items": plan_items,
        **_identity_fields(tenant_id, user_id),
    }
    first, last = plan_items[0]["start_at"], plan_items[-1]["end_at"]
    preview = f"计划 {len(plan_items)} 个时间段，{first} ~ {last}，确认后写入个人日程"
    return _draft_result(ACTION_STUDY_PLAN, payload, f"确认创建学习计划：{title}", preview)


@_draft_tool((ROLE_STUDENT,))
async def create_personal_task(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """生成个人待办草案（确认后写入新的 personal_tasks 行）。"""
    title = _require_text(params.get("title"), "title", MAX_TITLE_CHARS)
    category = (_clip(params.get("task_category") or params.get("category"), 32) or "TODO").upper()
    if category not in TASK_CATEGORIES:
        raise _InvalidArgument(f"task_category 仅支持 {sorted(TASK_CATEGORIES)}")
    priority = (_clip(params.get("priority"), 16) or "MEDIUM").upper()
    if priority not in PRIORITIES:
        raise _InvalidArgument(f"priority 仅支持 {sorted(PRIORITIES)}")

    payload: dict[str, Any] = {
        "title": title,
        "task_category": category,
        "priority": priority,
        "description": _clip(params.get("description"), MAX_DESCRIPTION_CHARS) or None,
        **_identity_fields(tenant_id, user_id),
    }
    for key in ("due_at", "planned_start_at", "planned_end_at"):
        raw = params.get(key)
        payload[key] = _iso(_parse_dt(raw, key)) if raw not in (None, "") else None
    if (
        payload["planned_start_at"]
        and payload["planned_end_at"]
        and _parse_dt(payload["planned_end_at"], "planned_end_at")
        <= _parse_dt(payload["planned_start_at"], "planned_start_at")
    ):
        raise _InvalidArgument("planned_end_at 必须晚于 planned_start_at")

    preview = f"个人待办「{title}」{category} / {priority}"
    if payload["due_at"]:
        preview = f"{preview}，截止 {payload['due_at']}"
    return _draft_result(ACTION_PERSONAL_TASK, payload, f"确认创建个人任务：{title}", preview)


@_draft_tool((ROLE_TEACHER,))
async def create_teaching_task(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """生成教学任务草案（task_category 固定 TEACHING）。"""
    title = _require_text(params.get("title"), "title", MAX_TITLE_CHARS)
    priority = (_clip(params.get("priority"), 16) or "MEDIUM").upper()
    if priority not in PRIORITIES:
        raise _InvalidArgument(f"priority 仅支持 {sorted(PRIORITIES)}")

    payload: dict[str, Any] = {
        "title": title,
        "task_category": "TEACHING",
        "priority": priority,
        "description": _clip(params.get("description"), MAX_DESCRIPTION_CHARS) or None,
        **_identity_fields(tenant_id, user_id),
    }
    for key in ("due_at", "planned_start_at", "planned_end_at"):
        raw = params.get(key)
        payload[key] = _iso(_parse_dt(raw, key)) if raw not in (None, "") else None

    preview = f"教学任务「{title}」{priority}"
    if payload["due_at"]:
        preview = f"{preview}，截止 {payload['due_at']}"
    return _draft_result(ACTION_TEACHING_TASK, payload, f"确认创建教学任务：{title}", preview)


@_draft_tool((ROLE_TEACHER,))
async def publish_class_notice(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """生成班级通知草案；payload 不含任何发布旁路字段（S-03）。"""
    notice_type, class_id, assignment_id, context = await _resolve_notice_target(
        session, tenant_id, user_id, params
    )
    title = _require_text(params.get("title"), "title", MAX_TITLE_CHARS)
    content = _require_text(
        params.get("notice_content") or params.get("content"), "notice_content", MAX_CONTENT_CHARS
    )
    publish_time = params.get("publish_time")
    payload = {
        "notice_type": notice_type,
        "target_class_id": str(class_id) if class_id else None,
        "assignment_id": str(assignment_id) if assignment_id else None,
        "title": title,
        "notice_content": content,
        "publish_time": (
            _iso(_parse_dt(publish_time, "publish_time"))
            if publish_time not in (None, "")
            else None
        ),
        **_identity_fields(tenant_id, user_id),
    }
    target = context.get("class_name") or context.get("assignment_title") or "班级"
    preview = f"{notice_type} → {target}，收件人 {context['recipient_count']} 人"
    return _draft_result(ACTION_CLASS_NOTICE, payload, f"确认发布通知：{title}", preview)


@_draft_tool((ROLE_STUDENT,))
async def submit_repair_order(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """生成宿舍报修草案；楼栋/房间由本人档案带出，不接受入参越权。"""
    profile = await _get_profile(session, tenant_id, user_id)
    if profile is None:
        return {"error": "NOT_FOUND", "message": "未找到学生模拟档案，无法带出楼栋房号"}
    building = _clip(profile.dorm_building, 64) or None
    room = _clip(profile.dorm_room, 32) or None
    if not building or not room:
        raise _InvalidArgument("档案缺少宿舍楼栋/房号，请先在个人资料中补充")

    description = _require_text(params.get("description"), "description", MAX_DESCRIPTION_CHARS)
    payload = {
        "building": building,
        "room": room,
        "category": _clip(params.get("category") or params.get("repair_category"), 32) or "其他",
        "description": description,
        "preferred_time": _clip(params.get("preferred_time"), 64) or None,
        "contact_phone": _clip(params.get("contact_phone") or profile.phone_mock, 32) or None,
        **_identity_fields(tenant_id, user_id),
    }
    preview = f"{building}{room} · {payload['category']} · 确认后生成 RP-YYYYMMDD-NNNN 模拟工单"
    return _draft_result(ACTION_REPAIR_REQUEST, payload, "确认提交宿舍报修单", preview)


async def _scholarship_eligibility(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, profile: PersonalProfile
) -> dict[str, Any]:
    gpa = await session.scalar(
        select(func.avg(SimGrade.gpa_point)).where(
            SimGrade.tenant_id == tenant_id, SimGrade.student_id == user_id
        )
    )
    return {
        "has_disciplinary_penalty": bool(profile.has_disciplinary_penalty),
        "grade": profile.grade,
        "major": profile.major,
        "gpa_average": _float(gpa),
        "checked_at": datetime.now(TZ_SHANGHAI).isoformat(),
    }


@_draft_tool((ROLE_STUDENT,))
async def apply_scholarship(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, params: dict[str, Any]
) -> dict[str, Any]:
    """生成奖学金申请草案，附带只读资格快照。"""
    title = _require_text(params.get("title"), "title", MAX_TITLE_CHARS)
    profile = await _get_profile(session, tenant_id, user_id)
    if profile is None:
        return {"error": "NOT_FOUND", "message": "未找到学生模拟档案"}

    eligibility = await _scholarship_eligibility(session, tenant_id, user_id, profile)
    payload = {
        "app_type": "SCHOLARSHIP",
        "title": title,
        "statement": _clip(params.get("statement"), MAX_DESCRIPTION_CHARS) or None,
        "eligibility_result": eligibility,
        **_identity_fields(tenant_id, user_id),
    }
    penalty = "存在处分记录，需人工复核" if eligibility["has_disciplinary_penalty"] else "无处分记录"
    preview = f"奖学金申请「{title}」· 资格快照：{penalty}"
    return _draft_result(ACTION_SCHOLARSHIP, payload, f"确认提交奖学金申请：{title}", preview)


# ---------------------------------------------------------------------------
# WRITE：confirm 期 in_tx（只 flush，不 commit）
# ---------------------------------------------------------------------------


async def create_study_plan_in_tx(
    session: AsyncSession, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """写入学习计划日程（personal_schedules）；仅 flush。"""
    tenant_id, user_id = _payload_ids(payload)
    title = _clip(payload.get("title"), MAX_TITLE_CHARS) or "学习计划"
    raw_items = payload.get("plan_items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("plan_items 必须为非空数组")

    rows: list[PersonalSchedule] = []
    for index, item in enumerate(raw_items[:MAX_STUDY_PLAN_ITEMS], start=1):
        if not isinstance(item, Mapping):
            raise ValueError(f"plan_items[{index}] 必须为对象")
        start_at = _parse_dt(item.get("start_at"), f"plan_items[{index}].start_at")
        end_at = _parse_dt(item.get("end_at"), f"plan_items[{index}].end_at")
        if end_at <= start_at:
            raise ValueError(f"plan_items[{index}] 的 end_at 必须晚于 start_at")
        rows.append(
            PersonalSchedule(
                tenant_id=tenant_id,
                user_id=user_id,
                schedule_type="STUDY_PLAN",
                title=_clip(item.get("description") or title, MAX_TITLE_CHARS),
                location=None,
                start_at=start_at,
                end_at=end_at,
                status="active",
                notes=_clip(payload.get("description"), MAX_DESCRIPTION_CHARS) or None,
            )
        )
    session.add_all(rows)
    await session.flush()
    return _in_tx_result(
        ACTION_STUDY_PLAN,
        "personal_schedules",
        [str(row.id) for row in rows],
        result={"schedule_count": len(rows), "title": title},
    )


async def _insert_personal_task(
    session: AsyncSession, payload: Mapping[str, Any], *, category: str
) -> dict[str, Any]:
    tenant_id, user_id = _payload_ids(payload)
    title = _clip(payload.get("title"), MAX_TITLE_CHARS)
    if not title:
        raise ValueError("title 不能为空")

    priority = (_clip(payload.get("priority"), 16) or "MEDIUM").upper()
    if priority not in PRIORITIES:
        raise ValueError(f"priority 仅支持 {sorted(PRIORITIES)}")
    planned_start_at = (
        _parse_dt(payload.get("planned_start_at"), "planned_start_at")
        if payload.get("planned_start_at")
        else None
    )
    planned_end_at = (
        _parse_dt(payload.get("planned_end_at"), "planned_end_at")
        if payload.get("planned_end_at")
        else None
    )
    if planned_start_at and planned_end_at and planned_end_at <= planned_start_at:
        raise ValueError("planned_end_at 必须晚于 planned_start_at")

    task = PersonalTask(
        tenant_id=tenant_id,
        user_id=user_id,
        source_type="AGENT",
        task_category=category,
        title=title,
        description=_clip(payload.get("description"), MAX_DESCRIPTION_CHARS) or None,
        status="pending",
        priority=priority,
        planned_start_at=planned_start_at,
        planned_end_at=planned_end_at,
        due_at=(
            _parse_dt(payload.get("due_at"), "due_at") if payload.get("due_at") else None
        ),
    )
    session.add(task)
    await session.flush()
    action_type = ACTION_TEACHING_TASK if category == "TEACHING" else ACTION_PERSONAL_TASK
    return _in_tx_result(
        action_type,
        "personal_tasks",
        [str(task.id)],
        result={"personal_task_id": str(task.id), "title": title, "task_category": category},
    )


async def create_personal_task_in_tx(
    session: AsyncSession, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """写入个人待办任务；仅 flush。"""
    return await _insert_personal_task(session, payload, category="TODO")


async def create_teaching_task_in_tx(
    session: AsyncSession, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """写入教学任务；仅 flush；仅 TEACHER 可执行。"""
    tenant_id, user_id = _payload_ids(payload)
    await _require_user_role(session, tenant_id, user_id, (ROLE_TEACHER,))
    return await _insert_personal_task(session, payload, category="TEACHING")


async def publish_class_notice_in_tx(
    session: AsyncSession, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """发布班级通知 + 收件明细（仅 published，无旁路字段）；仅 flush。"""
    tenant_id, user_id = _payload_ids(payload)
    await _require_user_role(session, tenant_id, user_id, (ROLE_TEACHER,))
    try:
        notice_type, class_id, assignment_id, _context = await _resolve_notice_target(
            session, tenant_id, user_id, payload
        )
        recipients = await _notice_recipients(
            session,
            tenant_id,
            notice_type=notice_type,
            class_id=class_id,
            assignment_id=assignment_id,
        )
    except _Forbidden as exc:
        raise PermissionError(f"TOOL_PERMISSION_DENIED: {exc}") from exc
    except _InvalidArgument as exc:
        raise ValueError(str(exc)) from exc

    title = _clip(payload.get("title"), MAX_TITLE_CHARS)
    content = _clip(payload.get("notice_content"), MAX_CONTENT_CHARS)
    if not title or not content:
        raise ValueError("title/notice_content 不能为空")

    publish_time = payload.get("publish_time")
    published_at = (
        _parse_dt(publish_time, "publish_time") if publish_time else datetime.now(TZ_SHANGHAI)
    )
    idem_key = _business_idempotency_key(ACTION_CLASS_NOTICE, tenant_id, user_id, payload)
    values = {
        "tenant_id": tenant_id,
        "sender_id": user_id,
        "target_class_id": class_id,
        "course_id": None,
        "notice_type": notice_type,
        "title": title,
        "content": content,
        "recipient_user_ids": [str(rid) for rid in recipients],
        "recipient_count": len(recipients),
        "status": "published",
        "idempotency_key": idem_key,
        "published_at": published_at,
        # P0-03：真实写工具产出真实数据，禁止被演示重置按 is_mock_data=true 清理
        "is_mock_data": False,
    }
    stmt = (
        pg_insert(BusinessNotification)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "sender_id", "idempotency_key"],
            index_where=text("idempotency_key IS NOT NULL"),
        )
        .returning(BusinessNotification.id)
    )
    notification_id = (await session.execute(stmt)).scalar_one_or_none()

    if notification_id is None:
        existing = await session.scalar(
            select(BusinessNotification).where(
                BusinessNotification.tenant_id == tenant_id,
                BusinessNotification.sender_id == user_id,
                BusinessNotification.idempotency_key == idem_key,
            )
        )
        if existing is None:
            raise RuntimeError("通知幂等键冲突但未回查到既有记录")
        return _in_tx_result(
            ACTION_CLASS_NOTICE,
            "business_notifications",
            [str(existing.id)],
            duplicate=True,
            result={
                "notification_id": str(existing.id),
                "recipient_count": existing.recipient_count,
                "notice_type": existing.notice_type,
            },
        )

    if recipients:
        await session.execute(
            pg_insert(BusinessNotificationRecipient)
            .values(
                [
                    {
                        "tenant_id": tenant_id,
                        "notification_id": notification_id,
                        "recipient_user_id": rid,
                    }
                    for rid in recipients
                ]
            )
            .on_conflict_do_nothing(
                index_elements=["notification_id", "recipient_user_id"]
            )
        )
    actual_count = int(
        await session.scalar(
            select(func.count())
            .select_from(BusinessNotificationRecipient)
            .where(BusinessNotificationRecipient.notification_id == notification_id)
        )
        or 0
    )
    if actual_count != len(recipients):
        # 契约要求 recipient_count 等于明细行数，并发/重试下以实际行数为准
        await session.execute(
            update(BusinessNotification)
            .where(BusinessNotification.id == notification_id)
            .values(recipient_count=actual_count)
        )
    await session.flush()
    return _in_tx_result(
        ACTION_CLASS_NOTICE,
        "business_notifications",
        [str(notification_id)],
        result={
            "notification_id": str(notification_id),
            "recipient_count": actual_count,
            "notice_type": notice_type,
        },
    )


async def _next_repair_order_no(
    session: AsyncSession, tenant_id: uuid.UUID, date_str: str
) -> str:
    """RP-YYYYMMDD-NNNN：优先 Redis INCR，不可用时回落到库内当日最大值 +1。"""
    seq: int | None = None
    seq_key = f"v11:repair_order_no:{date_str}"
    try:
        redis = get_redis()
        seq = int(await redis.incr(seq_key))
        if seq == 1:
            await redis.expire(seq_key, REPAIR_SEQ_TTL_SECONDS)
    except Exception:
        seq = None
    if seq is None:
        max_no = await session.scalar(
            select(func.max(BusinessRepairOrder.order_no)).where(
                BusinessRepairOrder.tenant_id == tenant_id,
                BusinessRepairOrder.order_no.like(ORDER_NO_LIKE_TEMPLATE.format(date=date_str)),
            )
        )
        tail = int(str(max_no).rsplit("-", 1)[-1]) if max_no else 0
        seq = tail + 1
    return f"RP-{date_str}-{seq:04d}"


async def submit_repair_order_in_tx(
    session: AsyncSession, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """写入报修工单（RP 单号）；仅 flush；幂等键冲突返回首次单号。"""
    tenant_id, user_id = _payload_ids(payload)
    await _require_user_role(session, tenant_id, user_id, (ROLE_STUDENT,))
    description = _clip(payload.get("description"), MAX_DESCRIPTION_CHARS)
    if not description:
        raise ValueError("description 不能为空")

    idem_key = _business_idempotency_key(ACTION_REPAIR_REQUEST, tenant_id, user_id, payload)
    date_str = datetime.now(TZ_SHANGHAI).strftime("%Y%m%d")
    repair_id: uuid.UUID | None = None
    order_no: str | None = None
    resolved = False
    conflict: IntegrityError | None = None
    for _ in range(REPAIR_NO_RETRIES):
        candidate_no = await _next_repair_order_no(session, tenant_id, date_str)
        try:
            async with session.begin_nested():
                stmt = (
                    pg_insert(BusinessRepairOrder)
                    .values(
                        tenant_id=tenant_id,
                        order_no=candidate_no,
                        student_id=user_id,
                        building=_clip(payload.get("building"), 64) or None,
                        room=_clip(payload.get("room"), 32) or None,
                        category=_clip(payload.get("category"), 32) or None,
                        description=description,
                        preferred_time=_clip(payload.get("preferred_time"), 64) or None,
                        contact_phone=_clip(payload.get("contact_phone"), 32) or None,
                        status="submitted",
                        idempotency_key=idem_key,
                        is_mock_data=False,
                    )
                    .on_conflict_do_nothing(
                        index_elements=["tenant_id", "idempotency_key"],
                        index_where=text("idempotency_key IS NOT NULL"),
                    )
                    .returning(BusinessRepairOrder.id)
                )
                repair_id = (await session.execute(stmt)).scalar_one_or_none()
            resolved = True
            order_no = candidate_no
            break
        except IntegrityError as exc:
            conflict = exc
    if not resolved:
        raise RuntimeError("报修单号生成冲突，请重试") from conflict

    if repair_id is None:
        existing = await session.scalar(
            select(BusinessRepairOrder).where(
                BusinessRepairOrder.tenant_id == tenant_id,
                BusinessRepairOrder.idempotency_key == idem_key,
            )
        )
        if existing is None:
            raise RuntimeError("报修幂等键冲突但未回查到既有记录")
        return _in_tx_result(
            ACTION_REPAIR_REQUEST,
            "business_repair_orders",
            [str(existing.id)],
            business_no=existing.order_no,
            duplicate=True,
            result={"repair_order_id": str(existing.id), "order_no": existing.order_no},
        )

    await session.flush()
    return _in_tx_result(
        ACTION_REPAIR_REQUEST,
        "business_repair_orders",
        [str(repair_id)],
        business_no=order_no,
        result={"repair_order_id": str(repair_id), "order_no": order_no},
    )


async def apply_scholarship_in_tx(
    session: AsyncSession, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """写入奖学金申请；仅 flush；幂等键冲突返回既有申请。"""
    tenant_id, user_id = _payload_ids(payload)
    await _require_user_role(session, tenant_id, user_id, (ROLE_STUDENT,))
    title = _clip(payload.get("title"), MAX_TITLE_CHARS)
    if not title:
        raise ValueError("title 不能为空")

    idem_key = _business_idempotency_key(ACTION_SCHOLARSHIP, tenant_id, user_id, payload)
    eligibility = payload.get("eligibility_result")
    stmt = (
        pg_insert(BusinessApplication)
        .values(
            tenant_id=tenant_id,
            user_id=user_id,
            app_type="SCHOLARSHIP",
            title=title,
            eligibility_result=eligibility if isinstance(eligibility, Mapping) else {},
            status="submitted",
            idempotency_key=idem_key,
            is_mock_data=False,
        )
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "user_id", "idempotency_key"],
            index_where=text("idempotency_key IS NOT NULL"),
        )
        .returning(BusinessApplication.id)
    )
    application_id = (await session.execute(stmt)).scalar_one_or_none()

    if application_id is None:
        existing = await session.scalar(
            select(BusinessApplication).where(
                BusinessApplication.tenant_id == tenant_id,
                BusinessApplication.user_id == user_id,
                BusinessApplication.idempotency_key == idem_key,
            )
        )
        if existing is None:
            raise RuntimeError("奖学金申请幂等键冲突但未回查到既有记录")
        return _in_tx_result(
            ACTION_SCHOLARSHIP,
            "business_applications",
            [str(existing.id)],
            duplicate=True,
            result={"application_id": str(existing.id), "app_type": existing.app_type},
        )

    await session.flush()
    return _in_tx_result(
        ACTION_SCHOLARSHIP,
        "business_applications",
        [str(application_id)],
        result={"application_id": str(application_id), "app_type": "SCHOLARSHIP"},
    )


# ---------------------------------------------------------------------------
# 工具定义与注册
# ---------------------------------------------------------------------------

_EMPTY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        payload["required"] = required
    return payload


_DRAFT_TASK_PROPERTIES: dict[str, Any] = {
    "title": {"type": "string", "description": "任务标题", "maxLength": MAX_TITLE_CHARS},
    "description": {"type": "string", "description": "任务说明"},
    "priority": {"type": "string", "enum": sorted(PRIORITIES)},
    "due_at": {"type": "string", "description": "截止时间 ISO8601"},
    "planned_start_at": {"type": "string", "description": "计划开始 ISO8601"},
    "planned_end_at": {"type": "string", "description": "计划结束 ISO8601"},
}

_NOTICE_PROPERTIES: dict[str, Any] = {
    "notice_type": {"type": "string", "enum": sorted(NOTICE_TYPES)},
    "target_class_id": {"type": "string", "description": "班级 UUID（须为本人任职班级）"},
    "assignment_id": {"type": "string", "description": "ASSIGNMENT_REMINDER 必填"},
    "title": {"type": "string", "maxLength": MAX_TITLE_CHARS},
    "notice_content": {"type": "string", "maxLength": MAX_CONTENT_CHARS},
    "publish_time": {"type": "string", "description": "计划发布时间 ISO8601"},
}


def build_tool_definitions() -> tuple[ToolDefinition, ...]:
    """13 个工具定义：7 READ（含只读草稿）+ 6 WRITE（两段式）。"""
    module = __name__
    return (
        ToolDefinition(
            name="get_student_profile",
            description="查询当前学生本人的模拟档案（学号/学院/专业/年级/班级/宿舍）。"
            "身份由运行时绑定，不接受 user_id 参数。",
            parameters=dict(_EMPTY_SCHEMA),
            kind="read",
            allowed_roles=(ROLE_STUDENT,),
            requires_confirmation=False,
            action_type=None,
            parallel_safe=True,
            handler_ref=f"{module}.get_student_profile",
        ),
        ToolDefinition(
            name="get_student_schedule",
            description="查询本人模拟课表与未来个人日程；可指定 days/semester。",
            parameters=_schema(
                {
                    "days": {"type": "integer", "minimum": 1, "maximum": 30},
                    "semester": {"type": "string", "maxLength": 32},
                    "include_personal": {"type": "boolean"},
                }
            ),
            kind="read",
            allowed_roles=(ROLE_STUDENT,),
            requires_confirmation=False,
            action_type=None,
            parallel_safe=True,
            handler_ref=f"{module}.get_student_schedule",
        ),
        ToolDefinition(
            name="get_exam_schedule",
            description="查询本人选课对应的模拟考试安排；可指定 days/include_past。",
            parameters=_schema(
                {
                    "days": {"type": "integer", "minimum": 1, "maximum": 180},
                    "include_past": {"type": "boolean"},
                }
            ),
            kind="read",
            allowed_roles=(ROLE_STUDENT,),
            requires_confirmation=False,
            action_type=None,
            parallel_safe=True,
            handler_ref=f"{module}.get_exam_schedule",
        ),
        ToolDefinition(
            name="get_teacher_profile",
            description="查询当前教师本人的模拟档案（工号/学院/职称/主讲课程/办公地点）。",
            parameters=dict(_EMPTY_SCHEMA),
            kind="read",
            allowed_roles=(ROLE_TEACHER,),
            requires_confirmation=False,
            action_type=None,
            parallel_safe=True,
            handler_ref=f"{module}.get_teacher_profile",
        ),
        ToolDefinition(
            name="get_teaching_schedule",
            description="查询本人授课课表与班主任班级；可指定 semester。",
            parameters=_schema(
                {
                    "semester": {"type": "string", "maxLength": 32},
                    "include_head_classes": {"type": "boolean"},
                }
            ),
            kind="read",
            allowed_roles=(ROLE_TEACHER,),
            requires_confirmation=False,
            action_type=None,
            parallel_safe=True,
            handler_ref=f"{module}.get_teaching_schedule",
        ),
        ToolDefinition(
            name="get_class_information",
            description="查询本人任职班级的名单、本人课程与作业未交统计；指定 class_id "
            "时返回单班级详情，越权返回 FORBIDDEN。",
            parameters=_schema(
                {
                    "class_id": {"type": "string", "description": "班级 UUID"},
                    "include_roster": {"type": "boolean"},
                }
            ),
            kind="read",
            allowed_roles=(ROLE_TEACHER,),
            requires_confirmation=False,
            action_type=None,
            parallel_safe=True,
            handler_ref=f"{module}.get_class_information",
        ),
        ToolDefinition(
            name="generate_class_notice",
            description="只读生成班级通知草稿（不发件、不落库）；发布需用户确认后续调用 "
            "publish_class_notice。",
            parameters=_schema(dict(_NOTICE_PROPERTIES)),
            kind="read",
            allowed_roles=(ROLE_TEACHER,),
            requires_confirmation=False,
            action_type=None,
            parallel_safe=True,
            handler_ref=f"{module}.generate_class_notice",
        ),
        ToolDefinition(
            name="create_study_plan",
            description="生成学习计划草案（确认后写入个人日程），不直接落库。",
            parameters=_schema(
                {
                    "title": {"type": "string", "maxLength": MAX_TITLE_CHARS},
                    "plan_items": {
                        "type": "array",
                        "maxItems": MAX_STUDY_PLAN_ITEMS,
                        "items": {
                            "type": "object",
                            "properties": {
                                "start_at": {"type": "string"},
                                "end_at": {"type": "string"},
                                "description": {"type": "string"},
                            },
                            "required": ["start_at", "end_at"],
                        },
                    },
                },
                required=["title", "plan_items"],
            ),
            kind="write",
            allowed_roles=(ROLE_STUDENT,),
            requires_confirmation=True,
            action_type=ACTION_STUDY_PLAN,
            parallel_safe=False,
            handler_ref=f"{module}.create_study_plan",
            in_tx_ref=f"{module}.create_study_plan_in_tx",
        ),
        ToolDefinition(
            name="create_personal_task",
            description="生成个人待办草案（确认后写入新的任务行），不直接落库。",
            parameters=_schema(
                {
                    **_DRAFT_TASK_PROPERTIES,
                    "task_category": {"type": "string", "enum": sorted(TASK_CATEGORIES)},
                },
                required=["title"],
            ),
            kind="write",
            allowed_roles=(ROLE_STUDENT,),
            requires_confirmation=True,
            action_type=ACTION_PERSONAL_TASK,
            parallel_safe=False,
            handler_ref=f"{module}.create_personal_task",
            in_tx_ref=f"{module}.create_personal_task_in_tx",
        ),
        ToolDefinition(
            name="create_teaching_task",
            description="生成教学任务草案（确认后写入 TEACHING 任务），不直接落库。",
            parameters=_schema(dict(_DRAFT_TASK_PROPERTIES), required=["title"]),
            kind="write",
            allowed_roles=(ROLE_TEACHER,),
            requires_confirmation=True,
            action_type=ACTION_TEACHING_TASK,
            parallel_safe=False,
            handler_ref=f"{module}.create_teaching_task",
            in_tx_ref=f"{module}.create_teaching_task_in_tx",
        ),
        ToolDefinition(
            name="publish_class_notice",
            description="生成班级通知发布草案（确认后写入通知与收件明细），不直接发布。",
            parameters=_schema(
                dict(_NOTICE_PROPERTIES),
                required=["title", "notice_content"],
            ),
            kind="write",
            allowed_roles=(ROLE_TEACHER,),
            requires_confirmation=True,
            action_type=ACTION_CLASS_NOTICE,
            parallel_safe=False,
            handler_ref=f"{module}.publish_class_notice",
            in_tx_ref=f"{module}.publish_class_notice_in_tx",
        ),
        ToolDefinition(
            name="submit_repair_order",
            description="生成宿舍报修草案（楼栋房号取自本人档案；确认后生成 RP 单号），不直接落库。",
            parameters=_schema(
                {
                    "category": {"type": "string", "maxLength": 32},
                    "description": {"type": "string", "maxLength": MAX_DESCRIPTION_CHARS},
                    "preferred_time": {"type": "string", "maxLength": 64},
                    "contact_phone": {"type": "string", "maxLength": 32},
                },
                required=["description"],
            ),
            kind="write",
            allowed_roles=(ROLE_STUDENT,),
            requires_confirmation=True,
            action_type=ACTION_REPAIR_REQUEST,
            parallel_safe=False,
            handler_ref=f"{module}.submit_repair_order",
            in_tx_ref=f"{module}.submit_repair_order_in_tx",
        ),
        ToolDefinition(
            name="apply_scholarship",
            description="生成奖学金申请草案（附资格快照），确认后才写入申请记录。",
            parameters=_schema(
                {
                    "title": {"type": "string", "maxLength": MAX_TITLE_CHARS},
                    "statement": {"type": "string", "maxLength": MAX_DESCRIPTION_CHARS},
                },
                required=["title"],
            ),
            kind="write",
            allowed_roles=(ROLE_STUDENT,),
            requires_confirmation=True,
            action_type=ACTION_SCHOLARSHIP,
            parallel_safe=False,
            handler_ref=f"{module}.apply_scholarship",
            in_tx_ref=f"{module}.apply_scholarship_in_tx",
        ),
    )


def register_personal_tools(registry: ToolRegistry | None = None) -> int:
    """注册 13 个个人/教师工具并登记写工具 action_type；返回注册数。

    幂等：`ToolRegistry.register` 同名覆盖，`reset()` 后可重复调用。
    """
    target = registry or TOOL_REGISTRY
    definitions = build_tool_definitions()
    for definition in definitions:
        target.register(definition)
    register_confirmable_action_types(*WRITE_ACTION_TYPES)
    return len(definitions)


REGISTERED_TOOL_COUNT = register_personal_tools()