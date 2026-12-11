"""校园知识问答 Skill（CAMPUS_RAG / SERVICE_GUIDE，ARCHITECTURE.md §6.2 / §7.1）。

强制受控 RAG：仅依据沙箱内官方资料回答；检索 0 命中时系统强制注入无依据拒答指令；
引用来源按文档聚合去重后经 citations 帧下发；SERVICE_GUIDE 联合办事指南上下文
并在回答末尾附带服务请求提交引导。
"""

from collections.abc import AsyncIterator

from app.modules.chat.prompts import (
    CAMPUS_RAG_SYSTEM_PROMPT,
    NO_EVIDENCE_INSTRUCTION,
    PARTIAL_EVIDENCE_INSTRUCTION,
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


def _guide_context_text(ctx: SkillContext) -> str | None:
    """SERVICE_GUIDE 指南上下文（与当前问题同包于 untrusted 边界）。"""
    guide = ctx.guide_context
    if guide is None:
        return None
    return (
        f"用户当前正在查阅办事指南《{guide.title}》（办理部门：{guide.department}）。"
        f"指南摘要：{guide.summary or '无'}。办理流程全文：{guide.process_content}"
    )


def _build_campus_messages(ctx: SkillContext) -> list[dict]:
    chunks = ctx.retrieved_chunks or []
    system_parts = [
        resolve_duty_prompt(ctx, CAMPUS_RAG_SYSTEM_PROMPT),
        "",
        wrap_untrusted_docs(chunks),
    ]
    if not chunks:
        # ARCHITECTURE.md §6.2 第 2 条：0 命中时系统强制注入无依据拒答指令
        system_parts += ["", NO_EVIDENCE_INSTRUCTION]
    else:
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


class CampusRagSkill(BaseAgentSkill):
    skill_id = "campus_rag"
    display_name = "校园知识问答"
    supported_intents = ("CAMPUS_RAG", "SERVICE_GUIDE")
    default_system_prompt = CAMPUS_RAG_SYSTEM_PROMPT

    async def handle(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]:
        citations = build_citations(ctx.retrieved_chunks)
        if citations:
            yield StreamEvent(event="citations", data={"citations": citations})
        async for chunk in ctx.gateway.chat_completion_stream(
            messages=_build_campus_messages(ctx), usage_type="CHAT"
        ):
            if chunk.delta:
                yield StreamEvent(event="delta", data={"content": chunk.delta})
            if chunk.finished and chunk.result is not None:
                yield finished_event(chunk.result)