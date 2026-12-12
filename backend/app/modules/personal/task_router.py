"""个人任务中心与日程端点（API_DESIGN.md §三.4 / §三.6；design.md C-PERSONAL-TASK@1）。

路由前缀 ``/api/v1/personal``，所有读写强制 ``user_id == current_user.id``；
按主键取资源但非本人一律 404（§1.2 ①）。

- ``POST /tasks``：``mode="manual"`` 生成 ``pending`` 待办；``mode="draft"`` 生成
  ``awaiting_confirmation`` 草案（返回 ``confirmation.nonce``），草案不写任何业务表。
- ``POST /tasks/{id}/confirm``：注入 ``build_executor()``；路由只做 JSON 形状校验，
  归属（404）与 ①~⑥ 六步、overrides 顺序判定统一由执行器在其独立事务内完成
  （C-CONFIRM-EXEC@1 / REQ-CF-01~04 / REQ-TX-04~05）。
- ``POST /tasks/{id}/cancel``：仅 ``pending``/``awaiting_confirmation``；终态 409。
- ``GET /tasks/{id}``：含最近 20 步轨迹（``trajectory_limit`` ≤ 50，截断显式标记）。
"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_current_user
from app.common.exceptions import BadRequestError
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import User
from app.modules.chat.tools.executor import build_executor
from app.modules.personal.schedule_service import (
    ScheduleCalendarOut,
    ScheduleIn,
    ScheduleOut,
    ScheduleService,
    ScheduleUpdate,
)
from app.modules.personal.task_service import (
    DEFAULT_TRAJECTORY_LIMIT,
    MAX_TRAJECTORY_LIMIT,
    ExecutionRecordOut,
    PersonalTaskService,
    TaskCreateOut,
    TaskDetailOut,
    TaskOut,
    TaskResultOut,
)

router = APIRouter(prefix="/api/v1/personal", tags=["personal-tasks"])
# T9（C-ROUTER-WIRING@1）按契约名 include；与 profile/knowledge 路由的命名口径一致
personal_task_router = router


class TaskCreate(BaseModel):
    """``mode=manual`` 与 ``mode=draft`` 共用请求体；draft 字段按 §三.4 必填。"""

    mode: Literal["manual", "draft"] = "manual"
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    source_type: Literal["MANUAL", "AGENT", "BUSINESS"] | None = None
    task_category: str | None = Field(default=None, max_length=32)
    pending_action_type: str | None = Field(default=None, max_length=64)
    pending_action_payload: dict[str, Any] | None = None
    priority: Literal["LOW", "MEDIUM", "HIGH"] = "MEDIUM"
    planned_start_at: datetime | None = None
    planned_end_at: datetime | None = None
    due_at: datetime | None = None
    conversation_id: UUID | None = None


class TaskUpdate(BaseModel):
    """未出现的字段不修改；显式 null 表示清空（时间/描述）。status 仅支持手动标记 completed。"""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    priority: Literal["LOW", "MEDIUM", "HIGH"] | None = None
    planned_start_at: datetime | None = None
    planned_end_at: datetime | None = None
    due_at: datetime | None = None
    status: Literal["completed"] | None = None


class ConfirmRequest(BaseModel):
    """仅做 JSON 形状校验；overrides 身份/白名单顺序由执行器按 REQ-CF-04 判定。"""

    confirmation_nonce: str = Field(min_length=1, max_length=200)
    overrides: dict[str, Any] | None = None


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("/tasks", response_model=Envelope[PageData[TaskOut]])
async def list_tasks(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: Literal[
        "pending",
        "awaiting_confirmation",
        "running",
        "completed",
        "failed",
        "cancelled",
    ]
    | None = Query(default=None),
    task_category: str | None = Query(default=None, max_length=32),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[PageData[TaskOut]]:
    svc = PersonalTaskService(session, current_user)
    data = await svc.list_tasks(
        page=page, page_size=page_size, status=status, task_category=task_category
    )
    return Envelope(data=data, request_id=_request_id(request))


@router.post("/tasks", response_model=Envelope[TaskCreateOut], status_code=201)
async def create_task(
    payload: TaskCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[TaskCreateOut]:
    svc = PersonalTaskService(session, current_user)
    if payload.mode == "draft":
        missing = [
            field
            for field in ("source_type", "pending_action_type", "task_category")
            if getattr(payload, field) is None
        ]
        if payload.pending_action_payload is None:
            missing.append("pending_action_payload")
        if missing:
            raise BadRequestError(f"mode=draft 缺少必填字段：{', '.join(missing)}")
        data = await svc.create_draft(
            title=payload.title,
            pending_action_type=payload.pending_action_type,
            pending_action_payload=payload.pending_action_payload,
            source_type=payload.source_type,
            task_category=payload.task_category,
            description=payload.description,
            priority=payload.priority,
            planned_start_at=payload.planned_start_at,
            planned_end_at=payload.planned_end_at,
            due_at=payload.due_at,
            conversation_id=payload.conversation_id,
        )
        return Envelope(data=data, request_id=_request_id(request))

    if payload.pending_action_type is not None or payload.pending_action_payload is not None:
        raise BadRequestError("mode=manual 不接受 pending_action_type/pending_action_payload")
    data = await svc.create_manual_task(
        title=payload.title,
        description=payload.description,
        task_category=payload.task_category or "TODO",
        priority=payload.priority,
        planned_start_at=payload.planned_start_at,
        planned_end_at=payload.planned_end_at,
        due_at=payload.due_at,
        conversation_id=payload.conversation_id,
    )
    return Envelope(message="任务创建成功", data=data, request_id=_request_id(request))


@router.get("/tasks/{task_id}", response_model=Envelope[TaskDetailOut])
async def get_task(
    task_id: UUID,
    request: Request,
    trajectory_limit: int = Query(default=DEFAULT_TRAJECTORY_LIMIT, ge=1, le=MAX_TRAJECTORY_LIMIT),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[TaskDetailOut]:
    svc = PersonalTaskService(session, current_user)
    data = await svc.get_task(task_id, trajectory_limit=trajectory_limit)
    return Envelope(data=data, request_id=_request_id(request))


@router.patch("/tasks/{task_id}", response_model=Envelope[TaskOut])
async def update_task(
    task_id: UUID,
    payload: TaskUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[TaskOut]:
    changes = payload.model_dump(exclude_unset=True, exclude={"status"})
    mark_completed = payload.status == "completed"
    if not changes and not mark_completed:
        raise BadRequestError("未提供任何可修改字段")
    svc = PersonalTaskService(session, current_user)
    data = await svc.update_task(task_id, changes=changes, mark_completed=mark_completed)
    return Envelope(data=data, request_id=_request_id(request))


@router.post("/tasks/{task_id}/confirm", response_model=Envelope[TaskResultOut])
async def confirm_task(
    task_id: UUID,
    payload: ConfirmRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[TaskResultOut]:
    svc = PersonalTaskService(session, current_user, confirm_executor=build_executor())
    data = await svc.confirm_task(
        task_id,
        confirmation_nonce=payload.confirmation_nonce,
        overrides=payload.overrides,
    )
    return Envelope(message="任务执行完成", data=data, request_id=_request_id(request))


@router.post("/tasks/{task_id}/cancel", response_model=Envelope[TaskOut])
async def cancel_task(
    task_id: UUID,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[TaskOut]:
    svc = PersonalTaskService(session, current_user)
    data = await svc.cancel_task(task_id)
    return Envelope(message="任务已取消", data=data, request_id=_request_id(request))


@router.get("/schedules", response_model=Envelope[ScheduleCalendarOut])
async def list_schedules(
    request: Request,
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    include_courses: bool = Query(default=False),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[ScheduleCalendarOut]:
    svc = ScheduleService(session, current_user)
    data = await svc.list_schedules(
        start_at=start_at, end_at=end_at, include_courses=include_courses
    )
    return Envelope(data=data, request_id=_request_id(request))


@router.post("/schedules", response_model=Envelope[ScheduleOut], status_code=201)
async def create_schedule(
    payload: ScheduleIn,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[ScheduleOut]:
    svc = ScheduleService(session, current_user)
    data = await svc.create_schedule(payload)
    return Envelope(message="日程创建成功", data=data, request_id=_request_id(request))


@router.patch("/schedules/{schedule_id}", response_model=Envelope[ScheduleOut])
async def update_schedule(
    schedule_id: UUID,
    payload: ScheduleUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[ScheduleOut]:
    svc = ScheduleService(session, current_user)
    data = await svc.update_schedule(schedule_id, payload)
    return Envelope(data=data, request_id=_request_id(request))


@router.delete("/schedules/{schedule_id}", response_model=Envelope[ScheduleOut])
async def cancel_schedule(
    schedule_id: UUID,
    request: Request,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[ScheduleOut]:
    svc = ScheduleService(session, current_user)
    data = await svc.cancel_schedule(schedule_id)
    return Envelope(message="日程已取消", data=data, request_id=_request_id(request))


@router.get("/execution-records", response_model=Envelope[PageData[ExecutionRecordOut]])
async def list_execution_records(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    task_id: UUID | None = Query(default=None),
    status: str | None = Query(default=None, max_length=20),
    tool_name: str | None = Query(default=None, max_length=64),
    verification_passed: Literal["true", "false", "null"] | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Envelope[PageData[ExecutionRecordOut]]:
    svc = PersonalTaskService(session, current_user)
    data = await svc.list_execution_records(
        page=page,
        page_size=page_size,
        task_id=task_id,
        status=status,
        tool_name=tool_name,
        verification_passed=verification_passed,
    )
    return Envelope(data=data, request_id=_request_id(request))