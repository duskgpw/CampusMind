"""教师业务路由（design.md C-TEACHER-ROUTES@1；REQ-API-02/03/04）。

- 只读端点（``schedule``/``classes``/``notifications``）全部经 ``CampusSimService``，
  身份只取 ``current_user.id/tenant_id``，不接受任何用户/教师过滤参数。
- ``GET /notifications`` 的唯一数据源是 ``CampusSimService.get_teacher_notifications``
  （本人 ``sender_id`` 的 ``published`` 通知），**不**复用学生读侧的 ``NotificationService``。
- 两个 POST 为薄转发：只接受 ``{task_id, confirmation_nonce, overrides?}``，不接收业务
  参数直接建行；缺 task_id/nonce → 409，动作与端点不符 → 409；动作未在工具注册表登记时
  由执行器返回 400（不假成功）。
- ``POST /assignments/{assignment_id}/reminders`` 额外前置作业归属校验：
  本租户内不存在 → 404，存在但非本人 → 403。
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import require_roles
from app.common.exceptions import ForbiddenError, NotFoundError
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import User
from app.modules.campus_sim.models import BusinessAssignment
from app.modules.campus_sim.service import CampusSimService
from app.modules.chat.tools.executor import build_executor
from app.modules.personal.notification_schemas import NotificationOut
from app.modules.personal.task_service import (
    ConfirmationRequiredError,
    PersonalTaskService,
    TaskResultOut,
)

router = APIRouter(prefix="/api/v1/teacher", tags=["teacher"])
teacher_router = router


class TeacherConfirmRequest(BaseModel):
    """薄转发统一请求体。

    两个必填字段声明为可选，目的是让「缺参」返回契约规定的
    ``409 CONFIRMATION_REQUIRED``，而不是 Pydantic 的 422。
    """

    task_id: UUID | None = None
    confirmation_nonce: str | None = Field(default=None, max_length=200)
    overrides: dict[str, Any] | None = None


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


async def _forward_confirm(
    payload: TeacherConfirmRequest,
    *,
    expected_action_type: str,
    session: AsyncSession,
    current_user: User,
) -> TaskResultOut:
    """薄转发：归属/状态/nonce/角色/业务写入全部交给执行器，路由只校验请求形状。"""
    if payload.task_id is None:
        raise ConfirmationRequiredError("缺少 task_id，请先创建待确认草案")
    if not payload.confirmation_nonce:
        raise ConfirmationRequiredError("缺少 confirmation_nonce，请从任务详情重新获取")

    service = PersonalTaskService(session, current_user, confirm_executor=build_executor())
    return await service.confirm_task(
        payload.task_id,
        confirmation_nonce=payload.confirmation_nonce,
        overrides=payload.overrides,
        expected_action_type=expected_action_type,
    )


@router.get("/schedule", response_model=Envelope[list[dict[str, Any]]])
async def get_schedule(
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("TEACHER")),
) -> Envelope[list[dict[str, Any]]]:
    rows = await CampusSimService(session).get_teacher_schedule(
        current_user.id, current_user.tenant_id
    )
    return Envelope(data=rows, request_id=_request_id(request))


@router.get("/classes", response_model=Envelope[list[dict[str, Any]]])
async def get_classes(
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("TEACHER")),
) -> Envelope[list[dict[str, Any]]]:
    rows = await CampusSimService(session).get_teacher_classes(
        current_user.id, current_user.tenant_id
    )
    return Envelope(data=rows, request_id=_request_id(request))


@router.get("/notifications", response_model=Envelope[PageData[NotificationOut]])
async def list_notifications(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("TEACHER")),
) -> Envelope[PageData[NotificationOut]]:
    items, total = await CampusSimService(session).get_teacher_notifications(
        current_user.id, current_user.tenant_id, page, page_size
    )
    data = PageData[NotificationOut](
        items=[NotificationOut.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )
    return Envelope(data=data, request_id=_request_id(request))


@router.post("/notifications", response_model=Envelope[TaskResultOut])
async def publish_class_notice(
    payload: TeacherConfirmRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("TEACHER")),
) -> Envelope[TaskResultOut]:
    data = await _forward_confirm(
        payload,
        expected_action_type="publish_class_notice",
        session=session,
        current_user=current_user,
    )
    return Envelope(message="班级通知已发布", data=data, request_id=_request_id(request))


@router.post("/assignments/{assignment_id}/reminders", response_model=Envelope[TaskResultOut])
async def send_assignment_reminder(
    assignment_id: UUID,
    payload: TeacherConfirmRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("TEACHER")),
) -> Envelope[TaskResultOut]:
    assignment = (
        await session.execute(
            select(BusinessAssignment).where(
                BusinessAssignment.id == assignment_id,
                BusinessAssignment.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if assignment is None:
        raise NotFoundError("作业不存在")
    if assignment.teacher_id != current_user.id:
        raise ForbiddenError("只能提醒本人发布的作业")

    # 催交动作复用已注册的 publish_class_notice 写工具（其 in_tx 已支持 ASSIGNMENT_REMINDER），
    # 强制对齐 notice_type/assignment_id 到路径归属，避免确认到非催交动作而落到「未知动作」。
    overrides = dict(payload.overrides or {})
    overrides["notice_type"] = "ASSIGNMENT_REMINDER"
    overrides["assignment_id"] = str(assignment_id)
    aligned = TeacherConfirmRequest(
        task_id=payload.task_id,
        confirmation_nonce=payload.confirmation_nonce,
        overrides=overrides,
    )

    data = await _forward_confirm(
        aligned,
        expected_action_type="publish_class_notice",
        session=session,
        current_user=current_user,
    )
    return Envelope(message="作业提醒已发送", data=data, request_id=_request_id(request))