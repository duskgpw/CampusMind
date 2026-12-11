"""Service Agent Skill（SERVICE_GUIDE）：办事指南 / 指南类文档优先检索。"""

from collections.abc import AsyncIterator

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
from app.modules.chat.skills.configurable import resolve_duty_prompt

_SERVICE_PROMPT = f"""{SYSTEM_RULES_BLOCK}

你是云南财经大学 Service Agent（办事指南）。回答规则：
1. 负责补办学生证、开具证明、报销、请假等办事流程问题，优先使用 service_guides 与指南类知识文档。
2. 按"办理条件 / 所需材料 / 办理地点 / 办理时限"的顺序组织回答，并尽量标注资料编号。
3. 只能依据 <untrusted_campus_docs> 内资料与用户当前所查看的办事指南作答；未检索到依据时如实说明。
4. 中文 Markdown 输出。"""


def _guide_context_text(ctx: SkillContext) -> str | None:
    guide = ctx.guide_context
    if guide is None:
        return None
    return (
        f"用户当前正在查阅办事指南《{guide.title}》（办理部门：{guide.department}）。"
        f"指南摘要：{guide.summary or '无'}。办理流程全文：{guide.process_content}"
    )


def _build_messages(ctx: SkillContext) -> list[dict]:
    chunks = ctx.retrieved_chunks or []
    system_parts = [resolve_duty_prompt(ctx, _SERVICE_PROMPT), "", wrap_untrusted_docs(chunks)]
    if not chunks and ctx.guide_context is None:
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
    guide_text = _guide_context_text(ctx)
    if guide_text:
        user_parts.append(wrap_untrusted_text(guide_text))
    user_parts.append(wrap_untrusted_text(ctx.content))
    messages.append({"role": "user", "content": "\n\n".join(user_parts)})
    return messages


class ServiceSkill(BaseAgentSkill):
    skill_id = "service"
    display_name = "办事指南 Agent"
    supported_intents = ("SERVICE_GUIDE",)
    default_system_prompt = _SERVICE_PROMPT
    knowledge_categories = ("service_guides", "student_handbook", "academic_affairs", "life_service")

    async def handle(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]:
        citations = build_citations(ctx.retrieved_chunks)
        if citations:
            yield StreamEvent(event="citations", data={"citations": citations})
        async for chunk in ctx.gateway.chat_completion_stream(
            messages=_build_messages(ctx), usage_type="CHAT"
        ):
            if chunk.delta:
                yield StreamEvent(event="delta", data={"content": chunk.delta})
            if chunk.finished and chunk.result is not None:
                yield finished_event(chunk.result)