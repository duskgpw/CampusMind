"""确认执行器：独立 UoW + 同事务回查 + 提交后回查补偿 + 脱敏执行记录。

契约：C-UOW@1 / C-CONFIRM-EXEC@1 / C-IDEMPOTENCY-EXEC@1 / C-AUDIT-EXEC@1
（REQ-TX-01~05、REQ-CF-01~04、REQ-ID-01~02、REQ-AU-01）。

关键约束（改动前请先读）：
- 执行器**自建** `SessionLocal()` 并 `async with session.begin()`；调用方传入的请求
  session 只作协议占位，绝不参与事务（REQ-TX-05：避免跨会话行锁自死锁）。
- 写工具实现（`in_tx_ref`）只允许 `flush()`，不得 `commit()`；提交边界只有本执行器。
- ①~⑥ 六步与 overrides 四步全部在行锁内完成；守卫类拒绝不改动任务与业务表
  （REQ-CF-04），执行期失败才置 `failed`（REQ-TX-03）。
- 提交后回查失败不能"撤销已提交数据"：置 `failed` + `verification_passed=false` +
  `result_payload.needs_reconciliation=true` 并抛 409，交由对账处理（REQ-TX-02）。
- `agent_execution_records` 只存 `sha256(canonical_json)` 前 16 hex 与字段名列表。
"""

from __future__ import annotations

import hashlib
import importlib
import inspect
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import AppError, BadRequestError, NotFoundError
from app.core.database import SessionLocal
from app.models import (
    AgentExecutionRecord,
    BusinessApplication,
    BusinessNotification,
    BusinessRepairOrder,
    PersonalSchedule,
    PersonalTask,
    User,
)
from app.modules.chat.tools.registry import TOOL_REGISTRY, ToolDefinition
from app.modules.personal.task_service import (
    ConfirmationRequiredError,
    DuplicateSubmissionError,
    InvalidTaskStateError,
    TZ_SHANGHAI,
    TaskResultOut,
    ToolPermissionDeniedError,
    build_canonical_payload_hash,
    canonical_json,
)

logger = logging.getLogger("app.chat.tools.executor")

# overrides 中禁止出现的身份/归属字段（REQ-CF-02）
IDENTITY_OVERRIDE_FIELDS = frozenset(
    {
        "user_id",
        "owner_id",
        "student_id",
        "teacher_id",
        "class_id",
        "target_class_id",
        "tenant_id",
    }
)

# 提交后回查（及同事务回查）支持的业务表；未登记的写工具跳过回查并告警。
_BUSINESS_MODELS: dict[str, type] = {
    "business_repair_orders": BusinessRepairOrder,
    "business_notifications": BusinessNotification,
    "business_applications": BusinessApplication,
    "personal_schedules": PersonalSchedule,
    "personal_tasks": PersonalTask,
}

# in_tx handler 未显式返回 business_table 时按动作类型推断回查目标
_ACTION_TABLE_HINTS: dict[str, str] = {
    "create_repair_request": "business_repair_orders",
    "submit_repair_order": "business_repair_orders",
    "publish_class_notice": "business_notifications",
    "apply_scholarship": "business_applications",
    "create_study_plan": "personal_schedules",
}

_DEFAULT_AGENT_KEY = "business_execution"
_RECORD_STATUS_COMPLETED = "completed"
_RECORD_STATUS_FAILED = "failed"
_RECORD_STATUS_DENIED = "DENIED"
_ERROR_VERIFICATION_FAILED = "verification_failed"
_ERROR_EXECUTION_FAILED = "execution_failed"
# agent_execution_records.action_type 为 VARCHAR(64)（V1.1 口径，0005 迁移同步），超长动作名仍截断，
# 完整动作名保存在 task.pending_action_type 与执行记录 tool_name 中。
_ACTION_TYPE_MAX_CHARS = 64


class VerificationFailedError(AppError):
    """提交后未读到期望业务行（REQ-TX-02，409）；任务已标记待对账，不得重试覆盖。"""

    code = "VERIFICATION_FAILED"
    http_status = 409


class OverrideValidationError(AppError):
    """overrides 白名单外字段（REQ-CF-04 第③步，422 VALIDATION_ERROR）。"""

    code = "VALIDATION_ERROR"
    http_status = 422


class _PermissionDeniedSignal(Exception):
    """④ 角色拒绝的内部信号：携带已快照的执行上下文，供回滚后写 DENIED 记录。"""

    def __init__(self, state: _ExecutionState, role: str) -> None:
        super().__init__("tool_permission_denied")
        self.state = state
        self.role = role


class _InTxVerificationSignal(Exception):
    """同事务回查未读到刚写入的业务行（回滚 + 置 failed）。"""

    def __init__(self, state: _ExecutionState) -> None:
        super().__init__("in_tx_verification_failed")
        self.state = state


@dataclass(slots=True)
class _ExecutionState:
    """执行上下文快照：rollback 会让 ORM 对象过期，后续短事务只能使用原始值。"""

    task_id: uuid.UUID
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    action_type: str
    agent_key: str
    tool_name: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    idempotency_key: str | None = None
    business_table: str = ""
    business_ids: list[uuid.UUID] = field(default_factory=list)
    record_id: uuid.UUID | None = None
    result_payload: dict[str, Any] = field(default_factory=dict)
    duplicate: bool = False
    order_no: str | None = None


# ---------------------------------------------------------------------------
# 公共工具
# ---------------------------------------------------------------------------


def validate_payload_hash(task: PersonalTask) -> bool:
    """⑥ canonical hash 校验的纯函数入口（供路由/服务层轻量前置复用）。"""
    action_type = task.pending_action_type
    if not action_type or not task.idempotency_key:
        return False
    expected = build_canonical_payload_hash(
        action_type,
        tenant_id=task.tenant_id,
        user_id=task.user_id,
        business_fields=task.pending_action_payload or {},
    )
    return expected == task.idempotency_key


def _digest(value: Any) -> str:
    """脱敏摘要：只存 canonical json 的 sha256 前 16 hex。"""
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()[:16]


def _payload_summary(payload: dict[str, Any]) -> dict[str, Any]:
    return {"payload_digest": _digest(payload), "fields": sorted(str(key) for key in payload)}


def _result_summary(
    result: dict[str, Any], *, duplicate: bool, order_no: str | None
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "result_digest": _digest(result),
        "fields": sorted(str(key) for key in result),
        "duplicate": duplicate,
    }
    # 业务单号是对账所需的非敏感标识，允许明文保存
    if order_no:
        summary["order_no"] = order_no
    return summary


def _registered_definitions() -> list[ToolDefinition]:
    """枚举注册表定义（ToolRegistry 只提供 get/specs，这里按约定读取内部映射）。"""
    definitions = getattr(TOOL_REGISTRY, "_definitions", None)
    if isinstance(definitions, dict):
        return list(definitions.values())
    return []


def _load_callable(ref: str):
    """按 `module.attr` / `module:attr` 约定解析 handler（不静态导入业务工具）。"""
    module_name, separator, attr = ref.partition(":")
    if not separator:
        module_name, _, attr = ref.rpartition(".")
    if not module_name or not attr:
        raise BadRequestError(f"工具实现引用非法：{ref}")
    module = importlib.import_module(module_name)
    target = getattr(module, attr, None)
    if target is None or not callable(target):
        raise BadRequestError(f"工具实现不可调用：{ref}")
    return target


def _as_uuid(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        return None


def _now() -> datetime:
    return datetime.now(TZ_SHANGHAI)


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------


class ToolTransactionExecutor:
    """`ConfirmExecutor` 的具体实现（T7 通过 `build_executor()` 注入）。"""

    async def __call__(
        self,
        session: AsyncSession,
        task: PersonalTask,
        *,
        overrides: dict[str, Any] | None = None,
        confirmation_nonce: str | None = None,
        expected_action_type: str | None = None,
    ) -> TaskResultOut:
        # 请求会话仅作协议占位：执行器隔离事务由 SessionLocal() 保证（REQ-TX-05）
        del session

        state = _ExecutionState(
            task_id=task.id,
            tenant_id=task.tenant_id,
            user_id=task.user_id,
            action_type=(task.pending_action_type or "")[:_ACTION_TYPE_MAX_CHARS],
            agent_key=str(
                (task.pending_action_payload or {}).get("agent_key") or _DEFAULT_AGENT_KEY
            )[:64],
        )
        started = time.perf_counter()
        execution_started = False

        try:
            async with SessionLocal() as exec_session:
                async with exec_session.begin():
                    locked = await self._lock_task(exec_session, state)  # ① 存在且属于本人
                    self._ensure_state(locked, expected_action_type)  # ② 状态 / 动作一致
                    definition = self._resolve_write_tool(locked)  # ③ 注册且需确认
                    state.tool_name = definition.name
                    role = await self._load_role(exec_session, state.user_id)  # ④ 角色
                    if role not in definition.allowed_roles:
                        raise _PermissionDeniedSignal(state, role)
                    self._consume_nonce(locked, confirmation_nonce)  # ⑤ nonce 一次性
                    payload, idempotency_key = self._apply_overrides(  # ⑥ + overrides 四步
                        locked, definition, overrides
                    )
                    state.payload = payload
                    state.idempotency_key = idempotency_key

                    locked.status = "running"
                    locked.confirmation_nonce = None
                    locked.error_message = None
                    if idempotency_key != locked.idempotency_key:
                        # 应用 overrides 后原子替换幂等键；不再回写其它已确认字段
                        locked.idempotency_key = idempotency_key
                    await exec_session.flush()
                    execution_started = True

                    result = await self._invoke_in_tx(exec_session, definition, state)
                    await exec_session.flush()
                    await self._resolve_business_refs(exec_session, state, result)
                    await self._backfill_task_id(exec_session, state)
                    await exec_session.flush()
                    await self._verify_in_tx(exec_session, state)

                    state.result_payload = self._build_result_payload(state, result)
                    record = await self._build_record(
                        exec_session,
                        state,
                        status=_RECORD_STATUS_COMPLETED,
                        permission_passed=True,
                        verification_passed=None,
                        output_summary=_result_summary(
                            result, duplicate=state.duplicate, order_no=state.order_no
                        ),
                        duration_ms=int((time.perf_counter() - started) * 1000),
                        error_code=None,
                    )
                    state.record_id = record.id

                    locked.status = "completed"
                    locked.executed_at = _now()
                    locked.result_payload = state.result_payload
                    locked.updated_at = func.now()
                    await exec_session.flush()

            await self._confirm_after_commit(state, started)
            return TaskResultOut(
                task_id=state.task_id,
                status="completed",
                result_payload=state.result_payload,
                duplicate=state.duplicate,
                message=(
                    "重复提交，已返回首次业务单号"
                    if state.duplicate
                    else "业务已完成并写入"
                ),
            )

        except _PermissionDeniedSignal as denied:
            await self._record_denied(denied, started)
            raise ToolPermissionDeniedError(
                f"当前角色 {denied.role or 'UNKNOWN'} 无权执行该动作"
            ) from denied

        except _InTxVerificationSignal as signal:
            if execution_started:
                await self._mark_failed(
                    signal.state,
                    error_code=_ERROR_VERIFICATION_FAILED,
                    message="事务内回查未读到期望业务行",
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
            raise BadRequestError("写入未通过事务内回查，已回滚") from signal

        except VerificationFailedError:
            # 提交后回查失败已由 _compensate 置 failed + needs_reconciliation + verification_passed=false，
            # 此处不得再 _mark_failed，否则同一任务会留下第二条执行记录（T10 观察 1）
            raise

        except Exception as exc:
            if execution_started:
                await self._mark_failed(
                    state,
                    error_code=getattr(exc, "code", _ERROR_EXECUTION_FAILED)
                    if isinstance(exc, AppError)
                    else _ERROR_EXECUTION_FAILED,
                    message=str(exc)[:500],
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
            raise

    # ---------- ①~⑥ ----------

    async def _lock_task(self, session: AsyncSession, state: _ExecutionState) -> PersonalTask:
        stmt = (
            select(PersonalTask)
            .where(
                PersonalTask.id == state.task_id,
                PersonalTask.user_id == state.user_id,
                PersonalTask.tenant_id == state.tenant_id,
            )
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        task = (await session.execute(stmt)).scalar_one_or_none()
        if task is None:
            raise NotFoundError("任务不存在")
        return task

    def _ensure_state(self, task: PersonalTask, expected_action_type: str | None) -> None:
        if task.status in {"completed", "failed", "cancelled"}:
            raise DuplicateSubmissionError("任务已终结，请重新发起以生成新任务")
        if task.status != "awaiting_confirmation":
            raise InvalidTaskStateError(
                f"当前状态 {task.status} 不允许确认，仅 awaiting_confirmation 可确认"
            )
        if expected_action_type is not None and task.pending_action_type != expected_action_type:
            raise InvalidTaskStateError("任务动作类型与端点不符")

    def _resolve_write_tool(self, task: PersonalTask) -> ToolDefinition:
        action_type = task.pending_action_type or ""
        for definition in _registered_definitions():
            if definition.kind != "write" or definition.action_type != action_type:
                continue
            if not definition.requires_confirmation or not definition.in_tx_ref:
                raise BadRequestError(f"动作 {action_type} 缺少确认标记或事务内实现")
            return definition
        raise BadRequestError(f"待确认动作未在工具注册表登记：{action_type or '(空)'}")

    async def _load_role(self, session: AsyncSession, user_id: uuid.UUID) -> str:
        role = (
            await session.execute(select(User.role).where(User.id == user_id))
        ).scalar_one_or_none()
        if role is None:
            raise NotFoundError("用户不存在")
        return str(role).strip().upper()

    @staticmethod
    def _consume_nonce(task: PersonalTask, confirmation_nonce: str | None) -> None:
        """⑤ nonce 校验；用户输入仅在调用方显式传入时比对（T7 前置校验后可不传）。"""
        if not task.confirmation_nonce:
            raise ConfirmationRequiredError("确认凭证无效或已过期，请从任务详情重新获取")
        if confirmation_nonce is not None and confirmation_nonce != task.confirmation_nonce:
            raise ConfirmationRequiredError("确认凭证无效或已过期，请从任务详情重新获取")

    def _apply_overrides(
        self,
        task: PersonalTask,
        definition: ToolDefinition,
        overrides: dict[str, Any] | None,
    ) -> tuple[dict[str, Any], str]:
        """overrides 四步：原文 hash → 身份字段 400 → 白名单 422 → 应用并重算幂等键。"""
        action_type = task.pending_action_type or ""
        business_fields = dict(task.pending_action_payload or {})

        # ⑥ 原始载荷 canonical hash 必须与 idempotency_key 一致
        if not validate_payload_hash(task):
            raise ConfirmationRequiredError("待确认动作载荷校验失败，请重新发起")

        if not overrides:
            return business_fields, task.idempotency_key or ""

        if not isinstance(overrides, dict):
            raise BadRequestError("overrides 必须为对象")

        identity_hits = sorted(IDENTITY_OVERRIDE_FIELDS.intersection(overrides))
        if identity_hits:
            raise BadRequestError(f"不可覆盖身份/归属字段：{', '.join(identity_hits)}")

        allowed = set((definition.parameters or {}).get("properties", {}) or {})
        unknown = sorted(set(overrides) - allowed)
        if unknown:
            raise OverrideValidationError(f"overrides 含白名单外字段：{', '.join(unknown)}")

        merged = {**business_fields, **overrides}
        idempotency_key = build_canonical_payload_hash(
            action_type,
            tenant_id=task.tenant_id,
            user_id=task.user_id,
            business_fields=merged,
        )
        return merged, idempotency_key

    # ---------- 写工具调用 ----------

    async def _invoke_in_tx(
        self,
        session: AsyncSession,
        definition: ToolDefinition,
        state: _ExecutionState,
    ) -> dict[str, Any]:
        handler = _load_callable(definition.in_tx_ref or "")
        call_payload = self._tool_payload(state)
        outcome = handler(session, call_payload)
        if inspect.isawaitable(outcome):
            outcome = await outcome
        if outcome is None:
            return {}
        if not isinstance(outcome, dict):
            raise BadRequestError(f"工具 {definition.name} 的事务内实现必须返回对象")
        return outcome

    @staticmethod
    def _tool_payload(state: _ExecutionState) -> dict[str, Any]:
        """只注入身份兜底与最终幂等键；不引入额外字段，保证与任务 canonical hash 同口径。

        T3 的 `*_in_tx` 会按「payload 去掉 idempotency_key」重算业务幂等键，任何额外键都会
        让跨任务去重失效，因此这里不注入 task_id/action_type/agent_key。
        """
        payload = dict(state.payload)
        payload.setdefault("tenant_id", str(state.tenant_id))
        payload.setdefault("user_id", str(state.user_id))
        payload["idempotency_key"] = state.idempotency_key
        return payload

    async def _resolve_business_refs(
        self, session: AsyncSession, state: _ExecutionState, result: dict[str, Any]
    ) -> None:
        verification = result.get("verification") or {}
        table = str(result.get("business_table") or verification.get("table") or "")
        if not table:
            table = _ACTION_TABLE_HINTS.get(state.action_type, "")
        raw_ids = result.get("business_ids") or [
            result.get("business_id"),
            result.get("record_id"),
            result.get("id"),
        ]
        ids: list[uuid.UUID] = []
        for raw in raw_ids:
            parsed = _as_uuid(raw)
            if parsed is not None and parsed not in ids:
                ids.append(parsed)
        order_no = result.get("business_no") or result.get("order_no")
        returned_id = ids[0] if ids else None
        state.duplicate = bool(result.get("duplicate", False))

        if table and (not ids or order_no is None):
            row = await self._fetch_business_row(session, table, returned_id, state.idempotency_key)
            if row is not None:
                if not ids:
                    ids = [row.id]
                order_no = order_no or getattr(row, "order_no", None)
                # handler 未回传任何行标识却按幂等键命中既有行：视为 ON CONFLICT 冲突
                if "duplicate" not in result and returned_id is None:
                    state.duplicate = True

        state.business_table = table or ""
        state.business_ids = ids
        state.record_id = ids[0] if ids else None
        state.order_no = str(order_no) if order_no else None
        result["business_table"] = table or None
        result["record_id"] = str(state.record_id) if state.record_id else None
        if state.order_no:
            result["order_no"] = state.order_no

    async def _backfill_task_id(self, session: AsyncSession, state: _ExecutionState) -> None:
        """把弱关联列 `task_id` 回填到业务行（in_tx 实现拿不到任务上下文）。"""
        model = _BUSINESS_MODELS.get(state.business_table)
        if model is None or not state.business_ids or not hasattr(model, "task_id"):
            return
        await session.execute(
            update(model)
            .where(model.id.in_(state.business_ids), model.task_id.is_(None))
            .values(task_id=state.task_id)
        )

    async def _verify_in_tx(self, session: AsyncSession, state: _ExecutionState) -> None:
        """同事务回查：刚写入的业务行必须在本事务内可见（否则回滚）。"""
        verified = await self._verify_rows(session, state)
        if verified is False:
            raise _InTxVerificationSignal(state)
        if verified is None:
            logger.warning(
                "in-tx verification skipped: action=%s has no registered table", state.action_type
            )

    async def _verify_rows(self, session: AsyncSession, state: _ExecutionState) -> bool | None:
        """业务行计数回查：命中行数不足期望数返回 False，无法回查返回 None。"""
        expected = len(state.business_ids)
        count = await self._count_business_rows(
            session, state.business_table, state.business_ids, state.idempotency_key
        )
        if count is None:
            return None
        return count >= (expected or 1)

    async def _count_business_rows(
        self,
        session: AsyncSession,
        table: str,
        record_ids: list[uuid.UUID],
        idempotency_key: str | None,
    ) -> int | None:
        model = _BUSINESS_MODELS.get(table)
        if model is None:
            return None
        if record_ids:
            stmt = select(func.count()).select_from(model).where(model.id.in_(record_ids))
        elif idempotency_key and hasattr(model, "idempotency_key"):
            stmt = select(func.count()).select_from(model).where(
                model.idempotency_key == idempotency_key
            )
        else:
            return None
        return (await session.execute(stmt)).scalar_one()

    async def _fetch_business_row(
        self,
        session: AsyncSession,
        table: str,
        record_id: uuid.UUID | None,
        idempotency_key: str | None,
    ) -> Any | None:
        model = _BUSINESS_MODELS.get(table)
        if model is None:
            return None
        if record_id is not None:
            stmt = select(model).where(model.id == record_id)
        elif idempotency_key and hasattr(model, "idempotency_key"):
            stmt = select(model).where(model.idempotency_key == idempotency_key)
        else:
            return None
        return (await session.execute(stmt)).scalar_one_or_none()

    def _table_of(self, state: _ExecutionState) -> str:
        return _ACTION_TABLE_HINTS.get(state.action_type, "")

    @staticmethod
    def _build_result_payload(state: _ExecutionState, result: dict[str, Any]) -> dict[str, Any]:
        return {
            "action_type": state.action_type,
            "business_table": result.get("business_table"),
            "record_id": result.get("record_id"),
            "record_ids": [str(rid) for rid in state.business_ids],
            "order_no": state.order_no,
            "duplicate": state.duplicate,
            "data": result.get("result") or result.get("result_payload") or {},
        }

    # ---------- 提交后回查 / 补偿 ----------

    async def _confirm_after_commit(self, state: _ExecutionState, started: float) -> None:
        table = state.business_table or self._table_of(state)
        verified: bool | None = None
        task_completed = False
        if table:
            async with SessionLocal() as verify_session:
                task_status = (
                    await verify_session.execute(
                        select(PersonalTask.status).where(PersonalTask.id == state.task_id)
                    )
                ).scalar_one_or_none()
                task_completed = task_status == "completed"
                verified = await self._verify_rows(verify_session, state)
        else:
            task_completed = True  # 未登记回查目标的动作：不判定业务表结果

        if verified is False or not task_completed:
            await self._compensate(state, started)
            raise VerificationFailedError("已提交数据未通过回查，任务已标记待对账")

        if state.record_id is not None:
            await self._update_record(state.record_id, verification_passed=True)

    async def _compensate(self, state: _ExecutionState, started: float) -> None:
        """提交后回查失败的补偿：置 failed + verification_passed=false + 待对账标记。"""
        try:
            async with SessionLocal() as session:
                async with session.begin():
                    await session.execute(
                        update(PersonalTask)
                        .where(
                            PersonalTask.id == state.task_id,
                            PersonalTask.status.in_(("running", "completed")),
                        )
                        .values(
                            status="failed",
                            error_message=_ERROR_VERIFICATION_FAILED,
                            result_payload={
                                **state.result_payload,
                                "needs_reconciliation": True,
                            },
                            updated_at=func.now(),
                        )
                    )
                    if state.record_id is not None:
                        await session.execute(
                            update(AgentExecutionRecord)
                            .where(AgentExecutionRecord.id == state.record_id)
                            .values(
                                status=_RECORD_STATUS_FAILED,
                                verification_passed=False,
                                error_code=_ERROR_VERIFICATION_FAILED,
                            )
                        )
                logger.error(
                    "post-commit verification failed task=%s action=%s",
                    state.task_id,
                    state.action_type,
                )
        except Exception:  # 补偿失败不能再掩盖原始 409，只记录待人工对账
            logger.exception("compensation for task=%s failed", state.task_id)

    async def _update_record(self, record_id: uuid.UUID, *, verification_passed: bool) -> None:
        try:
            async with SessionLocal() as session:
                async with session.begin():
                    await session.execute(
                        update(AgentExecutionRecord)
                        .where(AgentExecutionRecord.id == record_id)
                        .values(verification_passed=verification_passed)
                    )
        except Exception:  # 回查已通过，审计补写失败不应让用户看到执行失败
            logger.exception("update verification flag for record=%s failed", record_id)

    # ---------- 失败 / 拒绝记录 ----------

    async def _mark_failed(
        self,
        state: _ExecutionState,
        *,
        error_code: str,
        message: str,
        duration_ms: int,
    ) -> None:
        """执行期失败：独立短事务置 failed 并写一条 verification_passed=NULL 的执行记录。"""
        try:
            async with SessionLocal() as session:
                async with session.begin():
                    await session.execute(
                        update(PersonalTask)
                        .where(
                            PersonalTask.id == state.task_id,
                            PersonalTask.status.in_(("awaiting_confirmation", "running")),
                        )
                        .values(
                            status="failed",
                            error_message=message[:500] if message else error_code,
                            updated_at=func.now(),
                        )
                    )
                    await self._build_record(
                        session,
                        state,
                        status=_RECORD_STATUS_FAILED,
                        permission_passed=True,
                        verification_passed=None,
                        output_summary={},
                        duration_ms=duration_ms,
                        error_code=error_code,
                    )
        except Exception:
            logger.exception("mark task=%s failed after execution error", state.task_id)

    async def _record_denied(
        self, denied: _PermissionDeniedSignal, started: float
    ) -> None:
        """④ 拒绝：任务保持 awaiting_confirmation，仅落 DENIED 执行记录（REQ-CF-03）。"""
        try:
            async with SessionLocal() as session:
                async with session.begin():
                    await self._build_record(
                        session,
                        denied.state,
                        status=_RECORD_STATUS_DENIED,
                        permission_passed=False,
                        verification_passed=None,
                        output_summary={},
                        duration_ms=int((time.perf_counter() - started) * 1000),
                        error_code=ToolPermissionDeniedError.code,
                    )
        except Exception:
            logger.exception("record DENIED for task=%s failed", denied.state.task_id)

    # ---------- 执行记录 ----------

    async def _build_record(
        self,
        session: AsyncSession,
        state: _ExecutionState,
        *,
        status: str,
        permission_passed: bool,
        verification_passed: bool | None,
        output_summary: dict[str, Any],
        duration_ms: int,
        error_code: str | None,
    ) -> AgentExecutionRecord:
        step_index = (
            await session.execute(
                select(func.coalesce(func.max(AgentExecutionRecord.step_index), 0)).where(
                    AgentExecutionRecord.task_id == state.task_id
                )
            )
        ).scalar_one() + 1
        record = AgentExecutionRecord(
            id=uuid.uuid4(),
            tenant_id=state.tenant_id,
            task_id=state.task_id,
            user_id=state.user_id,
            step_index=step_index,
            agent_key=state.agent_key,
            tool_name=state.tool_name,
            action_type=state.action_type[:_ACTION_TYPE_MAX_CHARS] or "write",
            input_summary=_payload_summary(state.payload),
            permission_passed=permission_passed,
            user_confirmed=True,
            verification_passed=verification_passed,
            output_summary=output_summary,
            status=status,
            error_code=error_code,
            duration_ms=max(0, duration_ms),
        )
        session.add(record)
        await session.flush()
        return record


def build_executor() -> ToolTransactionExecutor:
    """T7 注入工厂：`PersonalTaskService(..., confirm_executor=build_executor())`。"""
    return ToolTransactionExecutor()