"""个人任务中心服务（design.md C-PERSONAL-TASK@1；API_DESIGN.md §2.5/§2.6/§2.8/§三.4）。

- 状态机（G-02 状态值一律小写）：
  ``pending → awaiting_confirmation → running → completed | failed``，
  取消旁路 ``pending|awaiting_confirmation → cancelled``，终态不可逆。
  PATCH 的「手动标记完成」是文档 §三.4 明确允许的旁路：``pending|awaiting_confirmation → completed``。
- 幂等：``(user_id, idempotency_key)`` 部分唯一（迁移 0003 已建），草案创建以
  ``INSERT ... ON CONFLICT DO NOTHING`` + 回查返回既有任务，不产生第二行。
- ``idempotency_key`` 取 §2.7 canonical hash 口径
  ``sha256(canonical_json({action_type, tenant_id, user_id, business_fields}))``，
  后续 confirm 执行器应用 overrides 后重算同一函数即可替换。
- 草案只写 ``personal_tasks``，不触碰任何 business_* 业务表（R3-18）。
- confirm 状态守卫在本模块完成，执行器由 V11-P0-06 注入，未装配时返回 400 而非伪成功。
- ``reap_stale_personal_tasks`` 为 ARQ cron 任务函数（G-17）：``running`` 超阈值置 ``failed``，
  ``agent_execution_records.verification_passed`` 保持 NULL（未知/中断），重复执行幂等。
"""

import hashlib
import json
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AppError, BadRequestError, NotFoundError
from app.common.schemas import PageData
from app.core.config import settings
from app.core.database import SessionLocal
from app.models import AgentExecutionRecord, PersonalTask, User

logger = logging.getLogger("app.personal.task")

TZ_SHANGHAI = timezone(timedelta(hours=8))

TASK_STATUSES = (
    "pending",
    "awaiting_confirmation",
    "running",
    "completed",
    "failed",
    "cancelled",
)
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})

# 状态机白名单：仅列出允许的流转目标，未列出即非法流转（409 INVALID_TASK_STATE）
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"awaiting_confirmation", "running", "cancelled"}),
    "awaiting_confirmation": frozenset({"running", "failed", "cancelled"}),
    "running": frozenset({"completed", "failed"}),
    "completed": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}

# 文档 §三.4 / DB 3.24：分类枚举保留大写（G-02 仅约束状态枚举）
SOURCE_TYPES = frozenset({"MANUAL", "AGENT", "BUSINESS"})
TASK_CATEGORIES = frozenset(
    {
        "STUDY_PLAN",
        "TODO",
        "REPAIR",
        "SCHOLARSHIP",
        "TEACHING",
        "NOTICE",
        "ASSIGNMENT_REMINDER",
    }
)
PRIORITIES = frozenset({"LOW", "MEDIUM", "HIGH"})

# 业务写工具（要求用户确认）；V11-P0-06 的 ToolRegistry 装配后经钩子补齐
_CONFIRMABLE_ACTION_TYPES: set[str] = {
    "create_repair_request",
    "create_study_plan",
    "send_assignment_reminder",
    "publish_class_notice",
}

STALE_TASK_THRESHOLD_SECONDS = 300
STALE_TASK_ERROR_MESSAGE = "execution_timeout"
DEFAULT_TRAJECTORY_LIMIT = 20
MAX_TRAJECTORY_LIMIT = 50


class InvalidTaskStateError(AppError):
    """非法状态流转 / 转发端点 action 不符（B-02，409）。"""

    code = "INVALID_TASK_STATE"
    http_status = 409


class ConfirmationRequiredError(AppError):
    """nonce 缺失、已消费或 payload canonical hash 不一致（409）。"""

    code = "CONFIRMATION_REQUIRED"
    http_status = 409


class DuplicateSubmissionError(AppError):
    """同一 task_id 重复 confirm（B-04，409）。"""

    code = "DUPLICATE_SUBMISSION"
    http_status = 409


class ToolPermissionDeniedError(AppError):
    """④ 当前用户角色不在工具 allowed_roles 内（403），由 confirm 执行器（下批）抛出。"""

    code = "TOOL_PERMISSION_DENIED"
    http_status = 403


def register_confirmable_action_types(*action_types: str) -> None:
    """ToolRegistry 装配后把 DB 注册的写工具并入本模块白名单（同一校验口径）。"""
    _CONFIRMABLE_ACTION_TYPES.update(a for a in action_types if a)


def canonical_json(value: Any) -> str:
    """确定性 JSON 序列化：键排序、紧凑分隔符、非原生类型退化为字符串。"""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def build_canonical_payload_hash(
    action_type: str,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    business_fields: dict[str, Any] | None,
) -> str:
    """§2.7 canonical hash：身份/归属字段取自任务与当前用户，不取客户端输入。"""
    body = {
        "action_type": action_type,
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
        "business_fields": business_fields or {},
    }
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


def generate_confirmation_nonce() -> str:
    """32 字节随机值（base64url，43 字符），一次性下发、confirm 成功后置空。"""
    return secrets.token_urlsafe(32)


def ensure_aware(value: datetime | None) -> datetime | None:
    """统一时间口径：naive 入参按 Asia/Shanghai 解释；存储为 TIMESTAMPTZ。"""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=TZ_SHANGHAI)


# ---------------------------------------------------------------------------
# DTO
# ---------------------------------------------------------------------------


class TrajectoryStep(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    step_index: int
    agent_key: str
    tool_name: str | None
    action_type: str
    status: str
    input_summary: dict
    output_summary: dict
    verification_passed: bool | None
    error_code: str | None
    duration_ms: int
    created_at: datetime


class ExecutionRecordOut(TrajectoryStep):
    """执行记录分页条目：额外带 task_id（轨迹页用）。"""

    task_id: uuid.UUID | None


class ConfirmationOut(BaseModel):
    nonce: str
    action_type: str


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_type: str
    task_category: str
    title: str
    description: str | None
    status: str
    priority: str
    planned_start_at: datetime | None
    planned_end_at: datetime | None
    due_at: datetime | None
    executed_at: datetime | None
    pending_action_type: str | None
    pending_action_payload: dict | None
    conversation_id: uuid.UUID | None
    result_payload: dict | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class TaskCreateOut(TaskOut):
    """创建响应：draft 返回 confirmation.nonce；duplicate=true 表示幂等命中既有草案。"""

    confirmation: ConfirmationOut | None = None
    duplicate: bool = False


class TaskDetailOut(TaskOut):
    trajectory: list[TrajectoryStep] = []
    trajectory_truncated: bool = False
    total_steps: int = 0
    confirmation: ConfirmationOut | None = None


class TaskResultOut(BaseModel):
    """confirm 响应（执行器落地后填充 result_payload 与真实单号）。

    ``verification``/``needs_reconciliation`` 为 V1.1 执行器可选的透出字段：
    既有字段保持不变，未提供时缺省为空。
    """

    task_id: uuid.UUID
    status: str
    result_payload: dict | None = None
    duplicate: bool = False
    message: str | None = None
    verification: dict | None = None
    needs_reconciliation: bool | None = None


class ConfirmExecutor(Protocol):
    """V11-P0-06 注入的确认执行器协议：独立事务内完成行锁 + ①~⑥ + 业务写入 + 回查。"""

    async def __call__(
        self,
        session: AsyncSession,
        task: PersonalTask,
        *,
        overrides: dict[str, Any] | None,
        confirmation_nonce: str | None = None,
        expected_action_type: str | None = None,
    ) -> TaskResultOut: ...


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class PersonalTaskService:
    def __init__(
        self,
        session: AsyncSession,
        user: User,
        *,
        confirm_executor: ConfirmExecutor | None = None,
    ) -> None:
        self.session = session
        self.user = user
        # 缓存归属键：rollback 会使 ORM 对象过期，事务后续操作不得再触碰 user 属性
        self.user_id = user.id
        self.tenant_id = user.tenant_id
        self.confirm_executor = confirm_executor

    # ---------- 查询 ----------

    async def list_tasks(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        task_category: str | None = None,
    ) -> PageData[TaskOut]:
        conditions = [
            PersonalTask.tenant_id == self.tenant_id,
            PersonalTask.user_id == self.user_id,
        ]
        if status is not None:
            if status not in TASK_STATUSES:
                raise BadRequestError(f"不支持的任务状态：{status}")
            conditions.append(PersonalTask.status == status)
        if task_category is not None:
            conditions.append(PersonalTask.task_category == task_category)

        stmt = (
            select(PersonalTask)
            .where(*conditions)
            .order_by(PersonalTask.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        tasks = (await self.session.execute(stmt)).scalars().all()
        total = await self._count(PersonalTask, conditions)
        return PageData[TaskOut](
            items=[TaskOut.model_validate(task) for task in tasks],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_task(
        self, task_id: uuid.UUID, *, trajectory_limit: int = DEFAULT_TRAJECTORY_LIMIT
    ) -> TaskDetailOut:
        task = await self._get_owned(task_id)
        limit = max(1, min(trajectory_limit, MAX_TRAJECTORY_LIMIT))
        conditions = [
            AgentExecutionRecord.task_id == task.id,
            AgentExecutionRecord.user_id == self.user_id,
        ]
        total_steps = await self._count(AgentExecutionRecord, conditions)
        recent = (
            await self.session.execute(
                select(AgentExecutionRecord)
                .where(*conditions)
                .order_by(AgentExecutionRecord.created_at.desc())
                .limit(limit)
            )
        ).scalars().all()
        detail = TaskDetailOut.model_validate(task)
        # 倒序取最近 N 步后反转回时间正序展示
        detail.trajectory = [TrajectoryStep.model_validate(row) for row in reversed(recent)]
        detail.total_steps = total_steps
        detail.trajectory_truncated = total_steps > len(detail.trajectory)
        detail.confirmation = self._confirmation_of(task)
        return detail

    async def list_execution_records(
        self,
        *,
        page: int,
        page_size: int,
        task_id: uuid.UUID | None = None,
        status: str | None = None,
        tool_name: str | None = None,
        verification_passed: str | None = None,
    ) -> PageData[ExecutionRecordOut]:
        """执行记录分页（§三.6）；verification_passed 三态：true / false / null（IS NULL）。"""
        conditions = [
            AgentExecutionRecord.tenant_id == self.tenant_id,
            AgentExecutionRecord.user_id == self.user_id,
        ]
        if task_id is not None:
            conditions.append(AgentExecutionRecord.task_id == task_id)
        if status is not None:
            conditions.append(AgentExecutionRecord.status == status)
        if tool_name is not None:
            conditions.append(AgentExecutionRecord.tool_name == tool_name)
        if verification_passed is not None:
            if verification_passed == "null":
                conditions.append(AgentExecutionRecord.verification_passed.is_(None))
            elif verification_passed in {"true", "false"}:
                conditions.append(
                    AgentExecutionRecord.verification_passed.is_(verification_passed == "true")
                )
            else:
                raise BadRequestError("verification_passed 仅支持 true/false/null")

        rows = (
            await self.session.execute(
                select(AgentExecutionRecord)
                .where(*conditions)
                .order_by(AgentExecutionRecord.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        total = await self._count(AgentExecutionRecord, conditions)
        return PageData[ExecutionRecordOut](
            items=[ExecutionRecordOut.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    # ---------- 创建 ----------

    async def create_manual_task(
        self,
        *,
        title: str,
        description: str | None = None,
        task_category: str = "TODO",
        priority: str = "MEDIUM",
        planned_start_at: datetime | None = None,
        planned_end_at: datetime | None = None,
        due_at: datetime | None = None,
        conversation_id: uuid.UUID | None = None,
    ) -> TaskCreateOut:
        title = self._validate_title(title)
        self._validate_category(task_category)
        self._validate_priority(priority)
        self._validate_window(planned_start_at, planned_end_at)

        task = PersonalTask(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            source_type="MANUAL",
            task_category=task_category,
            title=title,
            description=description,
            status="pending",
            priority=priority,
            planned_start_at=ensure_aware(planned_start_at),
            planned_end_at=ensure_aware(planned_end_at),
            due_at=ensure_aware(due_at),
            conversation_id=conversation_id,
        )
        self.session.add(task)
        await self.session.commit()
        await self.session.refresh(task)
        return TaskCreateOut.model_validate(task)

    async def create_draft(
        self,
        *,
        title: str,
        pending_action_type: str,
        pending_action_payload: dict[str, Any],
        source_type: str,
        task_category: str,
        description: str | None = None,
        priority: str = "MEDIUM",
        planned_start_at: datetime | None = None,
        planned_end_at: datetime | None = None,
        due_at: datetime | None = None,
        conversation_id: uuid.UUID | None = None,
    ) -> TaskCreateOut:
        """创建待确认草案（Agent 对话流与 REST ``mode="draft"`` 共用同一校验函数）。

        草案只落 ``personal_tasks``：``pending_action_payload`` + ``confirmation_nonce``，
        不写任何业务表；``idempotency_key`` 为 payload canonical hash，重试同 payload 命中既有草案。
        """
        title = self._validate_title(title)
        if source_type not in SOURCE_TYPES:
            raise BadRequestError(f"不支持的 source_type：{source_type}")
        self._validate_category(task_category)
        self._validate_priority(priority)
        self._validate_window(planned_start_at, planned_end_at)
        if not isinstance(pending_action_payload, dict) or not pending_action_payload:
            raise BadRequestError("pending_action_payload 必须为非空对象")
        if pending_action_type not in _CONFIRMABLE_ACTION_TYPES:
            raise BadRequestError(f"待确认动作未在工具注册表登记：{pending_action_type}")

        idempotency_key = build_canonical_payload_hash(
            pending_action_type,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            business_fields=pending_action_payload,
        )
        values = {
            "id": uuid.uuid4(),
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "source_type": source_type,
            "task_category": task_category,
            "title": title,
            "description": description,
            "status": "awaiting_confirmation",
            "priority": priority,
            "planned_start_at": ensure_aware(planned_start_at),
            "planned_end_at": ensure_aware(planned_end_at),
            "due_at": ensure_aware(due_at),
            "pending_action_type": pending_action_type,
            "pending_action_payload": pending_action_payload,
            "idempotency_key": idempotency_key,
            "confirmation_nonce": generate_confirmation_nonce(),
            "conversation_id": conversation_id,
        }
        stmt = (
            pg_insert(PersonalTask)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=["user_id", "idempotency_key"],
                index_where=text("idempotency_key IS NOT NULL"),
            )
            .returning(PersonalTask)
        )
        created = (await self.session.execute(stmt)).scalar_one_or_none()
        await self.session.commit()

        if created is not None:
            await self.session.refresh(created)
            out = TaskCreateOut.model_validate(created)
            out.confirmation = self._confirmation_of(created)
            return out

        existing = await self._find_by_idempotency_key(idempotency_key)
        if existing is None:
            # ON CONFLICT 命中但回查为空只可能出现在并发未提交的极端窗口，交由调用方重试
            raise BadRequestError("任务创建冲突，请稍后重试")
        logger.info("personal task draft deduplicated user=%s task=%s", self.user_id, existing.id)
        out = TaskCreateOut.model_validate(existing)
        out.duplicate = True
        out.confirmation = self._confirmation_of(existing)
        return out

    # ---------- 修改 / 取消 ----------

    async def update_task(
        self,
        task_id: uuid.UUID,
        *,
        changes: dict[str, Any],
        mark_completed: bool = False,
    ) -> TaskOut:
        task = await self._get_owned(task_id, for_update=True)
        try:
            return await self._apply_update(task, changes=changes, mark_completed=mark_completed)
        except Exception:
            # FOR UPDATE 行锁在异常路径必须释放，避免复用 session 时锁泄漏
            await self._rollback()
            raise

    async def _apply_update(
        self, task: PersonalTask, *, changes: dict[str, Any], mark_completed: bool
    ) -> TaskOut:
        if task.status in TERMINAL_STATUSES:
            raise InvalidTaskStateError("终态任务不可修改")
        for field in ("title", "priority"):
            if field in changes and changes[field] is None:
                raise BadRequestError(f"{field} 不可置空")

        if "priority" in changes:
            self._validate_priority(changes["priority"])

        if "title" in changes:
            task.title = self._validate_title(changes["title"])
        if "description" in changes:
            task.description = changes["description"]
        if "priority" in changes:
            task.priority = changes["priority"]
        if "due_at" in changes:
            task.due_at = ensure_aware(changes["due_at"])
        for field in ("planned_start_at", "planned_end_at"):
            if field in changes:
                setattr(task, field, ensure_aware(changes[field]))
        self._validate_window(task.planned_start_at, task.planned_end_at)

        if mark_completed:
            self._ensure_transition(task.status, "completed", manual_completion=True)
            task.status = "completed"
            task.executed_at = datetime.now(TZ_SHANGHAI)

        task.updated_at = datetime.now(TZ_SHANGHAI)
        await self.session.commit()
        await self.session.refresh(task)
        return TaskOut.model_validate(task)

    async def cancel_task(self, task_id: uuid.UUID) -> TaskOut:
        task = await self._get_owned(task_id, for_update=True)
        try:
            if task.status in TERMINAL_STATUSES:
                raise InvalidTaskStateError("终态任务不可取消")
            self._ensure_transition(task.status, "cancelled")
            task.status = "cancelled"
            task.confirmation_nonce = None
            task.updated_at = datetime.now(TZ_SHANGHAI)
            await self.session.commit()
        except Exception:
            await self._rollback()
            raise
        await self.session.refresh(task)
        return TaskOut.model_validate(task)

    # ---------- 确认（状态守卫；执行器由下一批注入） ----------

    async def confirm_task(
        self,
        task_id: uuid.UUID,
        *,
        confirmation_nonce: str,
        overrides: dict[str, Any] | None = None,
        expected_action_type: str | None = None,
    ) -> TaskResultOut:
        """注入执行器后只做归属前置并委派；未注入时沿用本模块守卫并返回 400（REQ-TX-04）。"""
        if self.confirm_executor is not None:
            return await self._confirm_via_executor(
                task_id,
                confirmation_nonce=confirmation_nonce,
                overrides=overrides,
                expected_action_type=expected_action_type,
            )

        task = await self._get_owned(task_id, for_update=True)
        try:
            return await self._confirm_locked(
                task,
                confirmation_nonce=confirmation_nonce,
                overrides=overrides,
                expected_action_type=expected_action_type,
            )
        except Exception:
            await self._rollback()
            raise

    async def _confirm_via_executor(
        self,
        task_id: uuid.UUID,
        *,
        confirmation_nonce: str,
        overrides: dict[str, Any] | None,
        expected_action_type: str | None,
    ) -> TaskResultOut:
        """轻量归属前置（普通 SELECT，无行锁）后把 ①~⑥ 交给执行器（REQ-TX-05）。

        请求 ``get_db`` session 若持 ``FOR UPDATE``，执行器的独立 ``SessionLocal``
        事务会与请求会话互等；行锁只能由执行器持有。
        """
        task = await self._get_owned(task_id)
        assert self.confirm_executor is not None
        result = await self.confirm_executor(
            self.session,
            task,
            overrides=overrides,
            confirmation_nonce=confirmation_nonce,
            expected_action_type=expected_action_type,
        )
        if result.needs_reconciliation is None:
            payload = result.result_payload or {}
            if "needs_reconciliation" in payload:
                result.needs_reconciliation = bool(payload["needs_reconciliation"])
        return result

    async def _confirm_locked(
        self,
        task: PersonalTask,
        *,
        confirmation_nonce: str,
        overrides: dict[str, Any] | None,
        expected_action_type: str | None,
    ) -> TaskResultOut:
        if task.status in TERMINAL_STATUSES:
            raise DuplicateSubmissionError("任务已终结，请重新发起以生成新任务")
        if task.status != "awaiting_confirmation":
            raise InvalidTaskStateError(
                f"当前状态 {task.status} 不允许确认，仅 awaiting_confirmation 可确认"
            )
        if not task.pending_action_type or task.pending_action_type not in _CONFIRMABLE_ACTION_TYPES:
            raise BadRequestError("任务待确认动作未在工具注册表登记")
        if expected_action_type is not None and task.pending_action_type != expected_action_type:
            raise InvalidTaskStateError("任务动作类型与端点不符")
        if not task.confirmation_nonce or confirmation_nonce != task.confirmation_nonce:
            raise ConfirmationRequiredError("确认凭证无效或已过期，请从任务详情重新获取")

        if self.confirm_executor is None:
            raise BadRequestError("确认执行器尚未装配（V11-P0-06），当前仅完成状态守卫")

        return await self.confirm_executor(self.session, task, overrides=overrides)

    # ---------- 内部 ----------

    async def transition(
        self,
        task_id: uuid.UUID,
        target_status: str,
        *,
        fields: dict[str, Any] | None = None,
        manual_completion: bool = False,
    ) -> TaskOut:
        """受控流转入口（下批执行器复用）：行锁 + 状态机白名单 + 单次 commit。"""
        task = await self._get_owned(task_id, for_update=True)
        try:
            self._ensure_transition(
                task.status, target_status, manual_completion=manual_completion
            )
            task.status = target_status
            for field, value in (fields or {}).items():
                setattr(task, field, value)
            task.updated_at = datetime.now(TZ_SHANGHAI)
            await self.session.commit()
        except Exception:
            await self._rollback()
            raise
        await self.session.refresh(task)
        return TaskOut.model_validate(task)

    async def _get_owned(self, task_id: uuid.UUID, *, for_update: bool = False) -> PersonalTask:
        stmt = (
            select(PersonalTask)
            .where(
                PersonalTask.id == task_id,
                PersonalTask.user_id == self.user_id,
                PersonalTask.tenant_id == self.tenant_id,
            )
            # 回滚后 identity map 中的对象已过期，强制以数据库值覆盖，避免异步下惰性刷新
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update()
        task = (await self.session.execute(stmt)).scalar_one_or_none()
        if task is None:
            raise NotFoundError("任务不存在")
        return task

    async def _find_by_idempotency_key(self, idempotency_key: str) -> PersonalTask | None:
        stmt = select(PersonalTask).where(
            PersonalTask.user_id == self.user_id,
            PersonalTask.idempotency_key == idempotency_key,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def _rollback(self) -> None:
        """异常路径回滚并刷新当前用户，保证同一 session 内后续调用不因过期对象失败。"""
        await self.session.rollback()
        try:
            await self.session.refresh(self.user)
        except Exception:  # user 可能已在并发事务中被移除，刷新失败不影响本次异常上抛
            logger.warning("refresh current user failed after rollback", exc_info=True)

    async def _count(self, model: type, conditions: list) -> int:
        stmt = select(func.count()).select_from(model).where(*conditions)
        return (await self.session.execute(stmt)).scalar_one()

    @staticmethod
    def _confirmation_of(task: PersonalTask) -> ConfirmationOut | None:
        if task.status != "awaiting_confirmation" or not task.confirmation_nonce:
            return None
        return ConfirmationOut(
            nonce=task.confirmation_nonce, action_type=task.pending_action_type or ""
        )

    @staticmethod
    def _ensure_transition(current: str, target: str, *, manual_completion: bool = False) -> None:
        if target not in TASK_STATUSES:
            raise BadRequestError(f"不支持的任务状态：{target}")
        if manual_completion and target == "completed" and current in {
            "pending",
            "awaiting_confirmation",
        }:
            return
        if target not in ALLOWED_TRANSITIONS.get(current, frozenset()):
            raise InvalidTaskStateError(f"当前状态 {current} 不允许流转到 {target}")

    @staticmethod
    def _validate_title(title: str | None) -> str:
        value = (title or "").strip()
        if not value:
            raise BadRequestError("任务标题不能为空")
        if len(value) > 200:
            raise BadRequestError("任务标题不得超过 200 字符")
        return value

    @staticmethod
    def _validate_category(task_category: str) -> None:
        if task_category not in TASK_CATEGORIES:
            raise BadRequestError(f"不支持的 task_category：{task_category}")

    @staticmethod
    def _validate_priority(priority: str) -> None:
        if priority not in PRIORITIES:
            raise BadRequestError(f"不支持的 priority：{priority}")

    @staticmethod
    def _validate_window(start: datetime | None, end: datetime | None) -> None:
        if start is None or end is None:
            return
        if ensure_aware(end) <= ensure_aware(start):
            raise BadRequestError("planned_end_at 必须晚于 planned_start_at")


# ---------------------------------------------------------------------------
# ARQ cron：超时回收（G-17）
# ---------------------------------------------------------------------------


def _stale_threshold_seconds() -> int:
    """阈值默认 300s；部署可用 V11_TASK_STALE_SECONDS 覆盖（不新增必填配置）。"""
    configured = getattr(settings, "V11_TASK_STALE_SECONDS", None)
    try:
        return int(configured) if configured is not None else STALE_TASK_THRESHOLD_SECONDS
    except (TypeError, ValueError):
        return STALE_TASK_THRESHOLD_SECONDS


async def reap_stale_personal_tasks(
    ctx: Any = None,
    *,
    threshold_seconds: int | None = None,
    session: AsyncSession | None = None,
) -> dict[str, Any]:
    """ARQ 定时任务（T9 注册到 worker cron）：``running`` 超时置 ``failed``。

    条件更新保证幂等（第二次执行匹配 0 行）；不写 ``agent_execution_records``，
    其 ``verification_passed`` 保持 NULL 以标识「进程中断、写后回查未知」。
    ``ctx`` 由 ARQ 传入（本函数不使用）；应用启动孤儿扫描与运维对账复用同一函数。
    """
    del ctx
    threshold = threshold_seconds if threshold_seconds is not None else _stale_threshold_seconds()
    cutoff = datetime.now(TZ_SHANGHAI) - timedelta(seconds=max(0, threshold))

    stmt = (
        update(PersonalTask)
        .where(
            PersonalTask.status == "running",
            PersonalTask.updated_at < cutoff,
        )
        .values(
            status="failed",
            error_message=STALE_TASK_ERROR_MESSAGE,
            updated_at=func.now(),
        )
        .returning(PersonalTask.id)
    )

    if session is not None:
        reaped_ids = (await session.execute(stmt)).all()
        await session.commit()
    else:
        async with SessionLocal() as own_session:
            reaped_ids = (await own_session.execute(stmt)).all()
            await own_session.commit()

    reaped = len(reaped_ids)
    if reaped:
        logger.warning("reaped %s stale personal task(s) after %ss", reaped, threshold)
    return {"reaped": reaped, "threshold_seconds": threshold}