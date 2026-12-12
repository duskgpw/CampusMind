"""学生业务路由（design.md C-STUDENT-ROUTES@1，REQ-API-01/03/04/05）。

- 只读：`/schedule`、`/exams`、`/grades` 的学生身份一律取自 ``current_user.id``，
  不接受客户端传入 user_id，因此不存在跨用户读取入口（student_id 恒为本人）。
- `GET /scholarships/eligibility`：P1 只读预检，不写业务表。
- 两个薄转发端点只做归属前置与委派：业务行由确认执行器在独立事务中写入，
  路由层不接收业务参数、不直接建行；缺 ``task_id`` 统一 409 ``CONFIRMATION_REQUIRED``。
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import require_roles
from app.common.schemas import Envelope
from app.core.database import get_db
from app.models import User
from app.modules.campus_sim.service import CampusSimService
from app.modules.chat.tools.executor import build_executor
from app.modules.personal.task_service import (
    ConfirmationRequiredError,
    PersonalTaskService,
    TaskResultOut,
)

router = APIRouter(prefix="/api/v1/student", tags=["student"])
student_router = router


class ConfirmForwardIn(BaseModel):
    """薄转发请求体（REQ-API-03）：仅确认凭据，不含业务参数。"""

    task_id: uuid.UUID | None = None
    confirmation_nonce: str | None = None
    overrides: dict[str, Any] | None = Field(default=None)


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


async def _forward_confirm(
    *,
    current_user: User,
    db: AsyncSession,
    payload: ConfirmForwardIn,
    expected_action_type: str,
) -> Envelope[TaskResultOut]:
    if payload.task_id is None:
        raise ConfirmationRequiredError("缺少 task_id，无法执行确认")
    if not payload.confirmation_nonce:
        raise ConfirmationRequiredError("缺少 confirmation_nonce，无法执行确认")

    service = PersonalTaskService(db, current_user, confirm_executor=build_executor())
    result = await service.confirm_task(
        payload.task_id,
        confirmation_nonce=payload.confirmation_nonce,
        overrides=payload.overrides,
        expected_action_type=expected_action_type,
    )
    return Envelope(message="任务已确认", data=result)


# ---------- 只读教务查询（本人数据） ----------


@router.get("/schedule", response_model=Envelope[list[dict]])
async def get_schedule(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("STUDENT")),
) -> Envelope[list[dict]]:
    data = await CampusSimService(db).get_student_schedule(
        current_user.id, current_user.tenant_id
    )
    return Envelope(message="查询成功", data=data, request_id=_request_id(request))


@router.get("/exams", response_model=Envelope[list[dict]])
async def get_exams(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("STUDENT")),
) -> Envelope[list[dict]]:
    data = await CampusSimService(db).get_exam_schedule(
        current_user.id, current_user.tenant_id
    )
    return Envelope(message="查询成功", data=data, request_id=_request_id(request))


@router.get("/grades", response_model=Envelope[list[dict]])
async def get_grades(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("STUDENT")),
) -> Envelope[list[dict]]:
    data = await CampusSimService(db).get_grades(
        current_user.id, current_user.tenant_id
    )
    return Envelope(message="查询成功", data=data, request_id=_request_id(request))


@router.get("/scholarships/eligibility", response_model=Envelope[dict])
async def get_scholarship_eligibility(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("STUDENT")),
) -> Envelope[dict]:
    """P1 只读预检：确定性阈值规则，结果标注 mock，不写业务表。"""
    data = await CampusSimService(db).scholarship_eligibility(
        current_user.id, current_user.tenant_id
    )
    return Envelope(message="查询成功", data=data, request_id=_request_id(request))


# ---------- 薄转发（P0 / P1） ----------


@router.post("/study-plans/confirm", response_model=Envelope[TaskResultOut])
async def confirm_study_plan(
    request: Request,
    payload: ConfirmForwardIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("STUDENT")),
) -> Envelope[TaskResultOut]:
    envelope = await _forward_confirm(
        current_user=current_user,
        db=db,
        payload=payload,
        expected_action_type="create_study_plan",
    )
    envelope.request_id = _request_id(request)
    return envelope


@router.post("/repair-orders", response_model=Envelope[TaskResultOut])
async def confirm_repair_order(
    request: Request,
    payload: ConfirmForwardIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles("STUDENT")),
) -> Envelope[TaskResultOut]:
    envelope = await _forward_confirm(
        current_user=current_user,
        db=db,
        payload=payload,
        expected_action_type="create_repair_request",
    )
    envelope.request_id = _request_id(request)
    return envelope