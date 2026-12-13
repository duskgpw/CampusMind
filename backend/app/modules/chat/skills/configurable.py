"""DB 驱动的 Agent Skill 装配（C-AGENT-REGISTRY@1）+ 工具循环（C-AGENT-SIX@1）。

`ConfigurableToolSkill` 由 `agent_registry` 行的 `duty_prompt`/`tool_whitelist`/`model_type`
构造：职责提示词来自 DB，工具白名单直接映射自 `TOOL_REGISTRY.specs(...)`（单一事实源，
不再维护内部 schema 副本）。`handle` 接入 `ToolRuntime`（C-TOOL-LOOP@1）：

- READ 结果既以 `tool_call` 事件透传，也合并进 `ctx.tool_results` 注入既有消息链路；
- WRITE 的 `pending_writes` 只创建 `personal_tasks` 草案（`PersonalTaskService.create_draft`，
  绝不写业务表），并产出 `confirmation_required` 事件供前端确认；
- 工具调用上限由 `ToolRuntime`（MAX_TOOL_CALLS=3）约束，本层再限定最多一轮「工具 + 生成」。

`DutyPromptSkill` 是把 DB `duty_prompt` 注入 `SkillContext` 的轻包装：内置 Skill 是无状态
单例，直接改写实例属性会跨请求串话，因此每次解析新建包装对象。
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.modules.chat.prompts import (
    NO_EVIDENCE_INSTRUCTION,
    PARTIAL_EVIDENCE_INSTRUCTION,
    SYSTEM_RULES_BLOCK,
    wrap_history_messages,
    wrap_untrusted_docs,
    wrap_untrusted_text,
)
from app.modules.chat.skills.base import (
    BaseAgentSkill,
    SkillContext,
    StreamEvent,
    build_citations,
    finished_event,
)
from app.modules.chat.tools.registry import TOOL_REGISTRY
from app.modules.chat.tools.runtime import ToolRuntime, ensure_tools_registered
from app.modules.personal.task_service import PersonalTaskService, TASK_CATEGORIES

logger = logging.getLogger("app.chat.skills.configurable")

_GENERIC_DUTY = "你是云南财经大学智能校园助手，必须依据官方资料或工具返回数据作答，未检索到依据时如实说明。"

# 允许「多轮读/拟稿 + 写工具草案 + 最终回复」闭环；末轮禁发 tools 确保输出文本不丢工具结果
_MAX_TOOL_ROUNDS = 4
_TZ_SHANGHAI = ZoneInfo("Asia/Shanghai")

# F1：业务执行 Agent 的写入动作强制规则（仅在该 skill 注入，避免影响公共问答）。
_WRITE_TOOL_RULE = (
    "【写入动作强制规则】若用户表达了明确的写入/办理动作（提交报修、发布班级通知、新建任务、"
    "制定并写入学习计划、申请奖学金、发送作业提醒），你必须调用对应的写工具生成待确认草案；"
    "禁止只给文字答复，禁止声称已执行。"
)

# pending_write.action_type → personal_tasks.task_category（必须为 TASK_CATEGORIES 之一）
_DRAFT_CATEGORY_BY_ACTION: dict[str, str] = {
    "create_study_plan": "STUDY_PLAN",
    "create_personal_task": "TODO",
    "create_teaching_task": "TEACHING",
    "publish_class_notice": "NOTICE",
    "create_repair_request": "REPAIR",
    "apply_scholarship": "SCHOLARSHIP",
}

_TOOL_RESULTS_MAX_CHARS = 4000


def resolve_duty_prompt(ctx: Any, default_prompt: str) -> str:
    """DB `duty_prompt` 优先：非空时以「系统规则块 + DB 职责」覆盖内置 prompt，空值回退内置默认。"""
    duty = getattr(ctx, "duty_prompt", None)
    if isinstance(duty, str) and duty.strip():
        return f"{SYSTEM_RULES_BLOCK}\n\n{duty.strip()}"
    return default_prompt


def _guide_context_text(ctx: SkillContext) -> str | None:
    guide = ctx.guide_context
    if guide is None:
        return None
    return (
        f"用户当前正在查阅办事指南《{guide.title}》（办理部门：{guide.department}）。"
        f"指南摘要：{guide.summary or '无'}。办理流程全文：{guide.process_content}"
    )


def _format_tool_results(results: list[dict[str, Any]]) -> str | None:
    """把 READ 工具成功结果整理为 `<tool_results>` 段（既有消息链路注入点）。"""
    lines: list[str] = []
    for entry in results or ():
        if not entry.get("ok") or entry.get("result") is None:
            continue
        name = str(entry.get("tool_name") or "tool")
        try:
            payload = json.dumps(entry["result"], ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            payload = str(entry["result"])
        lines.append(f"{name}: {payload[:_TOOL_RESULTS_MAX_CHARS]}")
    if not lines:
        return None
    return "<tool_results>\n" + "\n".join(lines) + "\n</tool_results>"


def _merge_tool_results(existing: str | None, results: list[dict[str, Any]]) -> str | None:
    fresh = _format_tool_results(results)
    if not fresh:
        return existing
    return f"{existing}\n{fresh}" if existing else fresh


def _tool_messages(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按 OpenAI 兼容格式把工具结果追加为 tool 消息，供下一轮生成读取。"""
    messages: list[dict[str, Any]] = []
    for entry in results or ():
        try:
            content = json.dumps(
                {
                    "ok": bool(entry.get("ok")),
                    "result": entry.get("result"),
                    "error": entry.get("error"),
                },
                ensure_ascii=False,
                default=str,
            )
        except (TypeError, ValueError):
            content = json.dumps({"ok": bool(entry.get("ok"))}, ensure_ascii=False)
        messages.append(
            {
                "role": "tool",
                "tool_call_id": str(entry.get("tool_call_id") or "tool"),
                "name": str(entry.get("tool_name") or "tool"),
                # tool 返回值属于外部不可信数据：统一转义并包入不可信边界，禁止闭合标签或指令穿透
                "content": wrap_untrusted_text(content),
            }
        )
    return messages


class ConfigurableToolSkill(BaseAgentSkill):
    """由注册表定义装配的 Agent：DB 职责提示词 + 白名单工具声明 + 受控 RAG + 工具循环。"""

    default_system_prompt: str = ""

    def __init__(
        self,
        *,
        agent_key: str,
        duty_prompt: str = "",
        tool_whitelist: tuple[str, ...] | list[str] = (),
        model_type: str = "CHAT",
        supported_intents: tuple[str, ...] = (),
        display_name: str = "",
        knowledge_categories: tuple[str, ...] | None = None,
        default_system_prompt: str | None = None,
        include_guide_context: bool = False,
    ) -> None:
        self.skill_id = agent_key
        self.display_name = display_name or agent_key
        self.supported_intents = tuple(supported_intents)
        self.knowledge_categories = tuple(knowledge_categories or ())
        # 顺序保留；未注册名字在 tool_payload 中由 specs() 静默忽略（避免上游 400）
        self.tool_whitelist = tuple(str(name) for name in tool_whitelist if str(name or "").strip())
        self.model_type = model_type or "CHAT"
        self._duty_prompt = duty_prompt or ""
        self.default_system_prompt = default_system_prompt or type(self).default_system_prompt
        self._default_system_prompt = self.default_system_prompt
        self._include_guide_context = include_guide_context

    # ---------- 工具声明 ----------

    def tool_payload(self) -> list[dict]:
        """白名单映射为 OpenAI 兼容 tools 列表（schema 单一来源：TOOL_REGISTRY）。"""
        ensure_tools_registered()
        return TOOL_REGISTRY.specs(self.tool_whitelist)

    # ---------- 提示词 / 消息 ----------

    def system_prompt(self) -> str:
        duty = self._duty_prompt.strip()
        if duty:
            return f"{SYSTEM_RULES_BLOCK}\n\n{duty}"
        if self._default_system_prompt:
            return self._default_system_prompt
        return f"{SYSTEM_RULES_BLOCK}\n\n{_GENERIC_DUTY}"

    def build_messages(self, ctx: SkillContext) -> list[dict]:
        chunks = ctx.retrieved_chunks or []
        auth_ctx_text = getattr(ctx, "authorized_context", None)
        system_parts = [self.system_prompt(), "", wrap_untrusted_docs(chunks)]
        if self.skill_id == "business_execution":
            system_parts.insert(1, _WRITE_TOOL_RULE)
            now_text = datetime.now(_TZ_SHANGHAI).strftime("%Y-%m-%d %H:%M (%A)")
            system_parts.insert(2, f"当前参考时间（Asia/Shanghai）：{now_text}")
        if not chunks and not (self._include_guide_context and ctx.guide_context is not None):
            system_parts += ["", NO_EVIDENCE_INSTRUCTION]
        elif chunks:
            system_parts += ["", PARTIAL_EVIDENCE_INSTRUCTION]
        if auth_ctx_text:
            system_parts += [
                "",
                "【已授权个人偏好与记忆使用规则】用户当前配置了已启用偏好或已确认记忆（见用户输入附带上下文）；"
                "回答个人规划、推荐或偏好相关问题时须主动遵循并说明，同时仍严禁编造未检索到的校园规定。",
            ]
        if ctx.tool_results:
            # 工具结果是外部不可信数据，进 system 前统一经转义沙箱，防止返回值注入指令或闭合标签
            system_parts += ["", wrap_untrusted_text(ctx.tool_results)]
        messages: list[dict] = [
            {"role": "system", "content": "\n".join(system_parts)},
            *wrap_history_messages(ctx.history),
        ]
        user_parts: list[str] = []
        guide_text = _guide_context_text(ctx) if self._include_guide_context else None
        if guide_text:
            user_parts.append(wrap_untrusted_text(guide_text))
        if auth_ctx_text:
            user_parts.append(wrap_untrusted_text(auth_ctx_text))
        prior_outputs = getattr(ctx, "prior_outputs", None) or {}
        for agent_key, answer in prior_outputs.items():
            if str(answer or "").strip():
                user_parts.append(
                    wrap_untrusted_text(f"前序协作者（{agent_key}）核查结果：\n{answer}")
                )
        user_parts.append(wrap_untrusted_text(ctx.content))
        messages.append({"role": "user", "content": "\n\n".join(user_parts)})
        return messages

    # ---------- 执行 ----------

    async def handle(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]:
        citations = build_citations(ctx.retrieved_chunks)
        if citations:
            yield StreamEvent(event="citations", data={"citations": citations})
        async for event in self._generate(ctx):
            yield event

    async def _generate(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]:
        tools = self.tool_payload()
        allowed = set(self.tool_whitelist)
        messages = self.build_messages(ctx)

        has_pending_writes = False
        for round_index in range(_MAX_TOOL_ROUNDS):
            is_last_round = round_index >= _MAX_TOOL_ROUNDS - 1
            buffered: list[str] = []
            result = None
            if is_last_round or has_pending_writes:
                round_tools = None
                tool_choice = None
            else:
                round_tools = tools if tools else None
                write_first_round = self.skill_id == "business_execution" and round_index == 0
                tool_choice = ("required" if write_first_round else "auto") if round_tools else None
            # 计费口径：整条请求只扣 1 次。首个请求（通常即最终答复轮）记 CHAT，
            # 工具循环的后续轮次一律 CHAT_SUBAGENT，避免多轮工具调用重复扣次。
            round_usage_type = "CHAT" if round_index == 0 else "CHAT_SUBAGENT"
            async for chunk in ctx.gateway.chat_completion_stream(
                messages=messages,
                model_type=self.model_type,
                usage_type=round_usage_type,
                tools=round_tools,
                tool_choice=tool_choice,
            ):
                if chunk.delta:
                    buffered.append(str(chunk.delta))
                if chunk.finished and chunk.result is not None:
                    result = chunk.result

            tool_calls = getattr(result, "tool_calls", None) if result is not None else None
            if not tool_calls or is_last_round:
                for piece in buffered:
                    yield StreamEvent(event="delta", data={"content": piece})
                if result is not None:
                    yield finished_event(result)
                return

            # 工具轮：READ 并行/身份绑定/授权由 ToolRuntime 统一保证
            run = await ToolRuntime().run(self.skill_id, ctx, tool_calls, allowed_tools=allowed)
            if run.pending_writes:
                has_pending_writes = True
            for event in run.events:
                yield StreamEvent(event="tool_call", data=event)
            ctx.tool_results = _merge_tool_results(ctx.tool_results, run.results)
            async for draft_event in self._draft_events(ctx, run.pending_writes):
                yield draft_event

            messages = self.build_messages(ctx)
            messages.append(
                {
                    "role": "assistant",
                    "content": "".join(buffered) or None,
                    "tool_calls": tool_calls,
                }
            )
            messages.extend(_tool_messages(run.results))

    # ---------- 写工具 → personal_tasks 草案（不写业务表） ----------

    async def _draft_events(
        self, ctx: SkillContext, pending_writes: list[dict[str, Any]]
    ) -> AsyncIterator[StreamEvent]:
        if not pending_writes:
            return
        service: PersonalTaskService | None = None
        for draft in pending_writes:
            action_type = str(draft.get("action_type") or "").strip()
            payload = dict(draft.get("payload") or {})
            if not action_type or not payload:
                logger.warning(
                    "跳过无法创建草案的写工具草案 action=%s tool=%s",
                    action_type or "(空)",
                    draft.get("tool_name"),
                )
                continue
            # 身份由运行时注入（REQ-TR-01）：payload 中的同名字段始终以 ctx.user 为准
            payload["tenant_id"] = str(ctx.user.tenant_id)
            payload["user_id"] = str(ctx.user.id)
            if service is None:
                service = PersonalTaskService(ctx.session, ctx.user)
            category = _DRAFT_CATEGORY_BY_ACTION.get(action_type, "TODO")
            if category not in TASK_CATEGORIES:  # pragma: no cover - 映射常量自检
                category = "TODO"
            try:
                created = await service.create_draft(
                    title=str(draft.get("title") or action_type),
                    pending_action_type=action_type,
                    pending_action_payload=payload,
                    source_type="AGENT",
                    task_category=category,
                    description=str(draft.get("preview") or "") or None,
                    conversation_id=getattr(ctx.conversation, "id", None),
                )
            except Exception as exc:  # noqa: BLE001 - 草案创建失败不得中断回答
                logger.warning("创建确认草案失败 action=%s: %s", action_type, exc)
                continue
            confirmation = created.confirmation
            yield StreamEvent(
                event="confirmation_required",
                data={
                    "task_id": str(created.id),
                    "action_type": action_type,
                    "nonce": confirmation.nonce if confirmation is not None else None,
                    "title": created.title,
                    "preview": str(draft.get("preview") or created.title),
                },
            )


class DutyPromptSkill(BaseAgentSkill):
    """内置 Skill 的 DB 职责包装：解析后把 `duty_prompt` 注入 `SkillContext`（不改写全局单例）。"""

    def __init__(self, skill: BaseAgentSkill, duty_prompt: str = "") -> None:
        self.skill_id = skill.skill_id
        self.display_name = skill.display_name
        self.supported_intents = skill.supported_intents
        self.knowledge_categories = getattr(skill, "knowledge_categories", ())
        self.default_system_prompt = getattr(skill, "default_system_prompt", "")
        self._skill = skill
        self._duty_prompt = (duty_prompt or "").strip()

    async def handle(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]:
        if self._duty_prompt and not str(getattr(ctx, "duty_prompt", "") or "").strip():
            try:
                # SkillContext 为可变 dataclass；T4 会补正式字段，此处对旧结构同样生效。
                setattr(ctx, "duty_prompt", self._duty_prompt)
            except AttributeError:  # pragma: no cover - 极端槽位冻结场景下静默降级
                pass
        async for event in self._skill.handle(ctx):
            yield event