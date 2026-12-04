"""混合问答 Skill（HYBRID，ARCHITECTURE.md §7.1）。

先检索校园政策作事实锚点，再结合通用大模型规划能力生成回答；
明确区分"学校规定"（注明资料编号）与"通用建议"（不得虚构学校具体规则）。
"""

from collections.abc import AsyncIterator

from app.modules.chat.prompts import (
    HYBRID_SYSTEM_PROMPT,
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


def _build_hybrid_messages(ctx: SkillContext) -> list[dict]:
    chunks = ctx.retrieved_chunks or []
    system_parts = [HYBRID_SYSTEM_PROMPT, "", wrap_untrusted_docs(chunks)]
    if ctx.tool_results:
        system_parts += ["", ctx.tool_results]
    messages: list[dict] = [{"role": "system", "content": "\n".join(system_parts)}]
    for message in ctx.history:
        messages.append({"role": message.role, "content": wrap_untrusted_text(message.content)})
    user_parts: list[str] = []
    guide = ctx.guide_context
    if guide is not None:
        guide_text = (
            f"用户当前正在查阅办事指南《{guide.title}》（办理部门：{guide.department}）。"
            f"指南摘要：{guide.summary or '无'}。办理流程全文：{guide.process_content}"
        )
        user_parts.append(wrap_untrusted_text(guide_text))
    user_parts.append(wrap_untrusted_text(ctx.content))
    messages.append({"role": "user", "content": "\n\n".join(user_parts)})
    return messages


class HybridSkill(BaseAgentSkill):
    skill_id = "hybrid"
    display_name = "混合问答"
    supported_intents = ("HYBRID",)

    async def handle(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]:
        citations = build_citations(ctx.retrieved_chunks)
        if citations:
            yield StreamEvent(event="citations", data={"citations": citations})
        async for chunk in ctx.gateway.chat_completion_stream(
            messages=_build_hybrid_messages(ctx), usage_type="CHAT"
        ):
            if chunk.delta:
                yield StreamEvent(event="delta", data={"content": chunk.delta})
            if chunk.finished and chunk.result is not None:
                yield finished_event(chunk.result)