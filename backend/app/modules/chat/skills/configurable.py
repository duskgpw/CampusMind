"""DB 驱动的 Agent Skill 装配（C-AGENT-REGISTRY@1）。

`ConfigurableToolSkill` 由 `agent_registry` 行的 `duty_prompt`/`tool_whitelist`/`model_type`
构造：职责提示词来自 DB，工具白名单映射为 OpenAI 兼容 `tools` 声明（工具调用循环由网关与
编排层接入，本层只负责装配与降级）。无白名单时退化为纯提示词受控 RAG 回答。

`DutyPromptSkill` 是把 DB `duty_prompt` 注入 `SkillContext` 的轻包装：内置 Skill 是无状态
单例，直接改写实例属性会跨请求串话，因此每次解析新建包装对象。
"""

from collections.abc import AsyncIterator
from typing import Any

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

# 工具白名单 → OpenAI 兼容 function schema（未登记的名字忽略，避免上游 400）
_TOOL_SPECS: dict[str, dict] = {
    "kb_search": {
        "description": "检索校园公开知识库，返回与查询最相关的官方资料片段。",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "检索词"}},
            "required": ["query"],
        },
    },
    "doc_search": {
        "description": "在指定文档范围内检索原文段落。",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "检索词"}},
            "required": ["query"],
        },
    },
    "datetime": {
        "description": "获取当前日期与时间（用于学期节点、作息时效性判断）。",
        "parameters": {"type": "object", "properties": {}},
    },
    "calculate": {
        "description": "计算仅含四则运算的数学表达式。",
        "parameters": {
            "type": "object",
            "properties": {"expression": {"type": "string", "description": "数学表达式"}},
            "required": ["expression"],
        },
    },
    "info_digest": {
        "description": "把长材料归纳为要点摘要。",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "待归纳文本"}},
            "required": ["text"],
        },
    },
}

_GENERIC_DUTY = "你是云南财经大学智能校园助手，必须依据 <untrusted_campus_docs> 内的官方资料作答，未检索到依据时如实说明。"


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


class ConfigurableToolSkill(BaseAgentSkill):
    """由注册表定义装配的 Agent：DB 职责提示词 + 白名单工具声明 + 受控 RAG。"""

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
        self.tool_whitelist = tuple(name for name in tool_whitelist if name in _TOOL_SPECS)
        self.model_type = model_type or "CHAT"
        self._duty_prompt = duty_prompt or ""
        self._default_system_prompt = default_system_prompt
        self._include_guide_context = include_guide_context

    def tool_payload(self) -> list[dict]:
        """白名单映射为 OpenAI 兼容 tools 列表；空白名单返回 []（不装配工具）。"""
        payload: list[dict] = []
        for name in self.tool_whitelist:
            spec = _TOOL_SPECS[name]
            payload.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": spec["description"],
                        "parameters": spec["parameters"],
                    },
                }
            )
        return payload

    def system_prompt(self) -> str:
        duty = self._duty_prompt.strip()
        if duty:
            return f"{SYSTEM_RULES_BLOCK}\n\n{duty}"
        if self._default_system_prompt:
            return self._default_system_prompt
        return f"{SYSTEM_RULES_BLOCK}\n\n{_GENERIC_DUTY}"

    def build_messages(self, ctx: SkillContext) -> list[dict]:
        chunks = ctx.retrieved_chunks or []
        system_parts = [self.system_prompt(), "", wrap_untrusted_docs(chunks)]
        if not chunks and not (self._include_guide_context and ctx.guide_context is not None):
            system_parts += ["", NO_EVIDENCE_INSTRUCTION]
        elif chunks:
            system_parts += ["", PARTIAL_EVIDENCE_INSTRUCTION]
        if ctx.tool_results:
            system_parts += ["", ctx.tool_results]
        messages: list[dict] = [
            {"role": "system", "content": "\n".join(system_parts)},
            *wrap_history_messages(ctx.history),
        ]
        user_parts: list[str] = []
        guide_text = _guide_context_text(ctx) if self._include_guide_context else None
        if guide_text:
            user_parts.append(wrap_untrusted_text(guide_text))
        user_parts.append(wrap_untrusted_text(ctx.content))
        messages.append({"role": "user", "content": "\n\n".join(user_parts)})
        return messages

    async def handle(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]:
        citations = build_citations(ctx.retrieved_chunks)
        if citations:
            yield StreamEvent(event="citations", data={"citations": citations})
        async for chunk in ctx.gateway.chat_completion_stream(
            messages=self.build_messages(ctx),
            model_type=self.model_type,
            usage_type="CHAT",
        ):
            if chunk.delta:
                yield StreamEvent(event="delta", data={"content": chunk.delta})
            if chunk.finished and chunk.result is not None:
                yield finished_event(chunk.result)


class DutyPromptSkill(BaseAgentSkill):
    """内置 Skill 的 DB 职责包装：解析后把 `duty_prompt` 注入 `SkillContext`（不改写全局单例）。"""

    def __init__(self, skill: BaseAgentSkill, duty_prompt: str = "") -> None:
        self.skill_id = skill.skill_id
        self.display_name = skill.display_name
        self.supported_intents = skill.supported_intents
        self.knowledge_categories = getattr(skill, "knowledge_categories", ())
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