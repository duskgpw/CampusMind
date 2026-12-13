"""统一工具执行入口（C-TOOL-LOOP@1 / REQ-TR-01~04）。

职责：
- **身份强绑定**：`user_id`/`tenant_id`/`role` 只从运行时 ``ctx.user`` 读取；LLM 在
  ``arguments`` 里携带的身份/归属字段一律丢弃（REQ-TR-01）。
- **授权**：工具必须在白名单（``allowed_tools``，缺省取 ``DEFAULT_AGENT_TOOLS[agent_key]``）
  **且** 当前角色在 ``ToolDefinition.allowed_roles`` 内，否则拒绝并写 DENIED 执行记录，
  以 ``ok=false`` 的 result + ``denied`` 条目返回（不抛裸异常，REQ-TR-02）。
- **READ**：``asyncio.gather`` 并行，每个调用独立 ``SessionLocal()``；单调用异常降级为
  ``ok=false``，不影响其他调用（REQ-TR-03）。
- **WRITE**：先调用 ``definition.handler_ref(ctx, args)`` 完成补全/权限预检/参数标准化
  （handler 属只读草案入口，绝不写业务表），再用返回的标准化数据打包成 ``pending_writes``
  供上层创建草案；handler 校验/越权失败时该调用 ``ok=false`` 且不生成草案
  （草案创建属 P0-07/上层，见 C-UOW@1 消费约定）。
- **循环上限**：单轮最多 ``MAX_TOOL_CALLS=3`` 次；总预算 ``settings.V11_TASK_TIMEOUT_SECONDS``
  秒，超时保留已完成结果并置 ``truncated=True``（REQ-TR-04）。

本模块不依赖 FastAPI 路由，也不改写 ``skills``/``orchestrator``；仅被 T6 的 Skill 调用。
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import inspect
import json
import logging
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import AgentExecutionRecord
from app.modules.chat.tools.personal_tools import register_personal_tools
from app.modules.chat.tools.public_tools import register_public_tools
from app.modules.chat.tools.registry import (
    DEFAULT_AGENT_TOOLS,
    TOOL_REGISTRY,
    ToolDefinition,
)

logger = logging.getLogger("app.chat.tools.runtime")

# 单轮工具调用上限（REQ-TR-04）
MAX_TOOL_CALLS = 3

# LLM 入参中必须丢弃的身份/归属字段（REQ-TR-01）。注意 ``class_id``/``target_class_id``
# 是业务查询/目标参数（如 get_class_information、publish_class_notice 需要），其归属
# 由 handler 内部再校验，故不在此丢弃，避免破坏正常工具语义。
IDENTITY_ARG_KEYS = frozenset(
    {"user_id", "owner_id", "student_id", "teacher_id", "tenant_id", "role"}
)

ERROR_PERMISSION_DENIED = "TOOL_PERMISSION_DENIED"
ERROR_TIMEOUT = "TOOL_TIMEOUT"
ERROR_TOOL = "TOOL_ERROR"
ERROR_INVALID_ARGUMENT = "INVALID_ARGUMENT"
# LLM 传回的 arguments 不是合法 JSON 对象：显式返回错误供模型重试，不得静默当空参数执行
ERROR_INVALID_ARGUMENT_JSON = "INVALID_ARGUMENT_JSON"

# 工具调用轮的生成长度上限：工具轮需要容纳完整 parameters JSON，放宽到 1024；
# 最终答复轮仍按调用方（含子 Agent 上限）约束，不使用该常量。
TOOL_ROUND_MAX_TOKENS = 1024

# 写工具 handler 返回的错误码 → 运行时错误语义（越权统一收敛到 TOOL_PERMISSION_DENIED）
_WRITE_HANDLER_ERRORS = {"FORBIDDEN": ERROR_PERMISSION_DENIED}

# ---------------------------------------------------------------------------
# 注册触发（C-TOOL-REGISTRY@1 消费侧）
# ---------------------------------------------------------------------------

_registered = False


def ensure_tools_registered() -> None:
    """幂等注册全部公共/个人工具，避免 T6 依赖模块 import 顺序。

    模块级 flag 保证只注册一次；``ToolRegistry.register`` 同名覆盖，重复调用安全。
    """
    global _registered
    if _registered:
        return
    register_public_tools(TOOL_REGISTRY)
    register_personal_tools(TOOL_REGISTRY)
    _registered = True


# ---------------------------------------------------------------------------
# 返回值 / 身份
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class ToolRunResult:
    """单轮工具循环结果（C-TOOL-LOOP@1）。

    - ``results``：按调用顺序的逐条结果 ``{tool_call_id, tool_name, ok, result, error}``。
    - ``events``：``tool_call`` 事件序列 ``{phase:start|end, tool_name, ok, summary}``。
    - ``pending_writes``：WRITE 草案 ``{tool_name, action_type, payload, title, preview}``。
    - ``denied``：被拒调用 ``{tool_call_id, tool_name, reason, role, message}``。
    - ``truncated``：是否因超过 3 次调用或总预算超时而截断。
    """

    results: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    pending_writes: list[dict[str, Any]] = field(default_factory=list)
    denied: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class _Identity:
    user_id: uuid.UUID | None
    tenant_id: uuid.UUID | None
    role: str


class _ScopedCtx:
    """给单次 READ 调用注入独立 session，其余属性透传原 ctx（不修改原对象）。"""

    __slots__ = ("_base", "session")

    def __init__(self, base: Any, session: Any) -> None:
        self._base = base
        self.session = session

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base, name)


def _field(source: Any, name: str) -> Any:
    if source is None:
        return None
    if isinstance(source, Mapping):
        return source.get(name)
    return getattr(source, name, None)


def _as_uuid(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if value is None:
        return None
    try:
        return uuid.UUID(str(value).strip())
    except (ValueError, AttributeError, TypeError):
        return None


def _identity_from_ctx(ctx: Any) -> _Identity:
    """身份只来自 ``ctx.user``（兼容平铺字段），绝不读工具 args。"""
    user = _field(ctx, "user")
    user_id = _as_uuid(_field(user, "id")) or _as_uuid(_field(ctx, "user_id"))
    tenant_id = _as_uuid(_field(user, "tenant_id")) or _as_uuid(_field(ctx, "tenant_id"))
    role = str(_field(user, "role") or _field(ctx, "role") or "").strip().upper()
    return _Identity(user_id=user_id, tenant_id=tenant_id, role=role)


# ---------------------------------------------------------------------------
# tool_call / handler 解析
# ---------------------------------------------------------------------------


def _parse_call(call: Any) -> tuple[str, dict[str, Any], str | None]:
    """兼容 OpenAI function-call 与简化 dict，返回 ``(tool_name, args, parse_error)``。

    ``arguments`` 是字符串但无法解析为 JSON 对象时返回 ``ERROR_INVALID_ARGUMENT_JSON``，
    调用方据此显式失败，绝不静默置空后执行工具（避免模型拿着错误参数继续跑）。
    """
    raw_name: Any = None
    raw_args: Any = None
    if isinstance(call, Mapping):
        func = call.get("function")
        if isinstance(func, Mapping):
            raw_name = func.get("name")
            raw_args = func.get("arguments")
        else:
            raw_name = call.get("name")
            raw_args = call.get("arguments", call.get("args", call.get("input")))
    else:
        raw_name = getattr(call, "name", None)
        raw_args = getattr(call, "arguments", None)

    name = str(raw_name or "").strip()
    parse_error: str | None = None
    parsed: Any = {}
    if isinstance(raw_args, str):
        if raw_args.strip():
            try:
                parsed = json.loads(raw_args)
            except json.JSONDecodeError:
                parsed = {}
                parse_error = ERROR_INVALID_ARGUMENT_JSON
    elif isinstance(raw_args, Mapping):
        parsed = dict(raw_args)
    if parse_error is None and not isinstance(parsed, Mapping):
        parsed = {}
        parse_error = ERROR_INVALID_ARGUMENT_JSON
    return name, dict(parsed), parse_error


def _call_id(call: Any, index: int) -> str:
    cid = _field(call, "id")
    return str(cid) if cid else f"call_{index}"


def _sanitize_args(args: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in args.items() if key not in IDENTITY_ARG_KEYS}


def _load_handler(ref: str):
    """按 ``module.attr`` / ``module:attr`` 约定解析 handler（不静态导入业务工具）。"""
    module_name, separator, attr = ref.partition(":")
    if not separator:
        module_name, _, attr = ref.rpartition(".")
    if not module_name or not attr:
        raise ValueError(f"工具实现引用非法：{ref}")
    module = importlib.import_module(module_name)
    target = getattr(module, attr, None)
    if target is None or not callable(target):
        raise ValueError(f"工具实现不可调用：{ref}")
    return target


async def _call_handler(handler: Any, ctx: Any, args: dict[str, Any], session: Any) -> Any:
    """兼容 ``handler(ctx, args, session)``（public）与 ``handler(ctx, args)``（personal）。"""
    positional = [
        p
        for p in inspect.signature(handler).parameters.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    outcome = handler(ctx, args, session) if len(positional) >= 3 else handler(ctx, args)
    if inspect.isawaitable(outcome):
        outcome = await outcome
    return outcome


# ---------------------------------------------------------------------------
# 工具运行时
# ---------------------------------------------------------------------------


class ToolRuntime:
    """统一工具执行入口；构造期即确保工具已注册（幂等）。"""

    def __init__(self) -> None:
        ensure_tools_registered()

    async def run(
        self,
        agent_key: str,
        ctx: Any,
        tool_calls: Any,
        allowed_tools: Any = None,
    ) -> ToolRunResult:
        ensure_tools_registered()
        identity = _identity_from_ctx(ctx)
        allowed = (
            set(allowed_tools)
            if allowed_tools is not None
            else set(DEFAULT_AGENT_TOOLS.get(agent_key, ()))
        )

        calls = list(tool_calls or [])
        accepted = calls[:MAX_TOOL_CALLS]
        truncated = len(calls) > MAX_TOOL_CALLS

        deadline = time.monotonic() + float(settings.V11_TASK_TIMEOUT_SECONDS)

        # 每个被受理调用的 start/end 事件按输入顺序收集，最后成对输出
        starts: dict[int, dict[str, Any]] = {}
        ends: dict[int, dict[str, Any]] = {}
        result_entries: dict[int, dict[str, Any]] = {}
        pending_writes: list[dict[str, Any]] = []
        denied: list[dict[str, Any]] = []
        read_jobs: list[tuple[int, ToolDefinition, dict[str, Any], str]] = []
        write_jobs: list[tuple[int, ToolDefinition, dict[str, Any], str]] = []

        for index, call in enumerate(accepted):
            name, raw_args, parse_error = _parse_call(call)
            tool_call_id = _call_id(call, index)
            args = _sanitize_args(raw_args)
            definition = TOOL_REGISTRY.get(name)
            starts[index] = {"phase": "start", "tool_name": name, "ok": None, "summary": ""}

            if parse_error:
                # 参数 JSON 非法：显式失败供模型重试；不执行工具、不产生草案
                logger.info("tool %s received invalid arguments JSON", name or "(空)")
                result_entries[index] = self._result(
                    tool_call_id, name, ok=False, result=None, error=parse_error
                )
                ends[index] = {
                    "phase": "end",
                    "tool_name": name,
                    "ok": False,
                    "summary": parse_error,
                }
                continue

            if not self._authorized(definition, identity.role, allowed):
                reason = "unknown_tool" if definition is None else "permission_denied"
                await self._record_denied(identity, agent_key, name, args)
                denied.append(
                    {
                        "tool_call_id": tool_call_id,
                        "tool_name": name,
                        "reason": reason,
                        "role": identity.role,
                        "message": ERROR_PERMISSION_DENIED,
                    }
                )
                result_entries[index] = self._result(
                    tool_call_id, name, ok=False, result=None, error=ERROR_PERMISSION_DENIED
                )
                ends[index] = {
                    "phase": "end",
                    "tool_name": name,
                    "ok": False,
                    "summary": ERROR_PERMISSION_DENIED,
                }
                continue

            if definition.kind == "read":
                read_jobs.append((index, definition, args, tool_call_id))
            else:
                write_jobs.append((index, definition, args, tool_call_id))

        # READ：并行独立 session；总预算内等待，超时保留已完成
        read_timeout_hit = False
        if read_jobs:
            tasks = {
                index: asyncio.ensure_future(self._execute_read(definition, ctx, args))
                for index, definition, args, _tcid in read_jobs
            }
            remaining = max(0.0, deadline - time.monotonic())
            done, pending = await asyncio.wait(tasks.values(), timeout=remaining)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
                read_timeout_hit = True

            for index, definition, _args, tool_call_id in read_jobs:
                task = tasks[index]
                if task in pending or task.cancelled():
                    entry = self._result(
                        tool_call_id, definition.name, ok=False, result=None, error=ERROR_TIMEOUT
                    )
                    summary = ERROR_TIMEOUT
                else:
                    entry, summary = self._collect_read_result(task, tool_call_id, definition.name)
                result_entries[index] = entry
                ends[index] = {
                    "phase": "end",
                    "tool_name": definition.name,
                    "ok": bool(entry["ok"]),
                    "summary": summary,
                }
        if read_timeout_hit:
            truncated = True

        # WRITE：先跑只读草案 handler 完成校验/补全/标准化，再产出 pending_writes（不落库）
        for index, definition, args, tool_call_id in write_jobs:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                truncated = True
                result_entries[index] = self._result(
                    tool_call_id, definition.name, ok=False, result=None, error=ERROR_TIMEOUT
                )
                ends[index] = {
                    "phase": "end",
                    "tool_name": definition.name,
                    "ok": False,
                    "summary": ERROR_TIMEOUT,
                }
                continue
            draft, error = await self._prepare_write(definition, ctx, args)
            if draft is None:
                result_entries[index] = self._result(
                    tool_call_id, definition.name, ok=False, result=None, error=error
                )
                ends[index] = {
                    "phase": "end",
                    "tool_name": definition.name,
                    "ok": False,
                    "summary": error,
                }
                continue
            pending_writes.append(draft)
            result_entries[index] = self._result(
                tool_call_id,
                definition.name,
                ok=True,
                result={"action_type": draft["action_type"], "pending": True},
                error=None,
            )
            ends[index] = {
                "phase": "end",
                "tool_name": definition.name,
                "ok": True,
                "summary": "pending_confirmation",
            }

        events: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        for index in range(len(accepted)):
            events.append(starts[index])
            events.append(ends[index])
            results.append(result_entries[index])

        return ToolRunResult(
            results=results,
            events=events,
            pending_writes=pending_writes,
            denied=denied,
            truncated=truncated,
        )

    # ---------- 授权 ----------

    @staticmethod
    def _authorized(
        definition: ToolDefinition | None, role: str, allowed: set[str]
    ) -> bool:
        if definition is None:
            return False
        if definition.name not in allowed:
            return False
        return role in definition.allowed_roles

    # ---------- READ ----------

    async def _execute_read(
        self, definition: ToolDefinition, ctx: Any, args: dict[str, Any]
    ) -> Any:
        handler = _load_handler(definition.handler_ref)
        async with SessionLocal() as session:
            scoped = _ScopedCtx(ctx, session)
            return await _call_handler(handler, scoped, args, session)

    def _collect_read_result(
        self, task: asyncio.Future, tool_call_id: str, tool_name: str
    ) -> tuple[dict[str, Any], str]:
        try:
            data = task.result()
        except Exception as exc:  # 单调用失败降级，不拖垮整轮
            logger.warning("read tool %s failed: %s", tool_name, type(exc).__name__)
            return (
                self._result(
                    tool_call_id, tool_name, ok=False, result=None, error=ERROR_TOOL
                ),
                f"{ERROR_TOOL}:{type(exc).__name__}",
            )
        if isinstance(data, Mapping) and data.get("error"):
            return (
                self._result(
                    tool_call_id, tool_name, ok=False, result=data, error=str(data["error"])
                ),
                str(data["error"]),
            )
        return (
            self._result(tool_call_id, tool_name, ok=True, result=data, error=None),
            "ok",
        )

    # ---------- WRITE（草案，不落库） ----------

    async def _prepare_write(
        self, definition: ToolDefinition, ctx: Any, args: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str | None]:
        """执行写工具草案 handler；返回 ``(pending_write, None)`` 或 ``(None, error)``。

        handler 是只读草案入口（补全档案字段、校验班级归属/参数），失败时不生成草案。
        """
        try:
            handler = _load_handler(definition.handler_ref)
            async with SessionLocal() as session:
                scoped = _ScopedCtx(ctx, session)
                outcome = await _call_handler(handler, scoped, args, session)
        except PermissionError:
            return None, ERROR_PERMISSION_DENIED
        except ValueError as exc:
            logger.info("write tool %s rejected: %s", definition.name, exc)
            return None, ERROR_INVALID_ARGUMENT
        except Exception as exc:  # handler 内部异常不得生成草案
            logger.warning("write tool %s failed: %s", definition.name, type(exc).__name__)
            return None, ERROR_TOOL

        if isinstance(outcome, Mapping) and outcome.get("error"):
            code = str(outcome["error"])
            return None, _WRITE_HANDLER_ERRORS.get(code, code)
        if not isinstance(outcome, Mapping) or not isinstance(outcome.get("payload"), Mapping):
            logger.warning("write tool %s returned invalid draft", definition.name)
            return None, ERROR_TOOL
        return self._build_pending_write(definition, outcome), None

    @staticmethod
    def _build_pending_write(
        definition: ToolDefinition, draft: Mapping[str, Any]
    ) -> dict[str, Any]:
        payload = dict(draft.get("payload") or {})
        # 身份由草案创建方按 ctx 注入（既有契约）：标准化载荷中的身份字段在此边界剥离，
        # 避免重复身份或伪造值进入待确认卡片
        payload.pop("tenant_id", None)
        payload.pop("user_id", None)
        action_type = str(draft.get("action_type") or definition.action_type or "")
        title = str(draft.get("title") or "").strip() or definition.description[:60]
        preview = str(draft.get("preview") or "").strip() or definition.description[:120]
        return {
            "tool_name": definition.name,
            "action_type": action_type,
            "payload": payload,
            "title": title,
            "preview": preview,
        }

    # ---------- 结果 / 审计 ----------

    @staticmethod
    def _result(
        tool_call_id: str,
        tool_name: str,
        *,
        ok: bool,
        result: Any,
        error: str | None,
    ) -> dict[str, Any]:
        return {
            "tool_call_id": tool_call_id,
            "tool_name": tool_name,
            "ok": ok,
            "result": result,
            "error": error,
        }

    async def _record_denied(
        self,
        identity: _Identity,
        agent_key: str,
        tool_name: str,
        args: dict[str, Any],
    ) -> None:
        """独立短事务写 DENIED 执行记录（REQ-TR-02）；失败只告警，不影响返回。"""
        if identity.user_id is None or identity.tenant_id is None:
            logger.warning("skip DENIED record for %s: missing runtime identity", tool_name)
            return
        try:
            async with SessionLocal() as session:
                async with session.begin():
                    session.add(
                        AgentExecutionRecord(
                            id=uuid.uuid4(),
                            tenant_id=identity.tenant_id,
                            task_id=None,
                            run_log_id=None,
                            user_id=identity.user_id,
                            conversation_id=None,
                            step_index=1,
                            agent_key=agent_key[:64] or "unknown",
                            tool_name=tool_name[:64] or None,
                            action_type="read",
                            input_summary=_payload_summary(args),
                            permission_passed=False,
                            user_confirmed=None,
                            verification_passed=None,
                            output_summary={},
                            status="DENIED",
                            error_code=ERROR_PERMISSION_DENIED,
                            duration_ms=0,
                        )
                    )
                    await session.flush()
        except Exception:  # 审计失败不能掩盖授权拒绝语义
            logger.exception("record DENIED for tool=%s failed", tool_name)


def _payload_summary(payload: Mapping[str, Any]) -> dict[str, Any]:
    """脱敏摘要：只存字段名与 canonical json 的 sha256 前 16 hex，不存明文。"""
    canonical = json.dumps(
        {str(key): payload[key] for key in sorted(payload, key=str)},
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    return {
        "payload_digest": hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16],
        "fields": sorted(str(key) for key in payload),
    }