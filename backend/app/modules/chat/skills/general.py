"""通用对话 Skill（GENERAL，ARCHITECTURE.md §7.1）。

直接调用通用对话生成能力，不强塞校园文档干扰回答质量；确定性工具结果
（日期时间/数学计算）若命中则以 <tool_results> 注入 system prompt。
"""

from collections.abc import AsyncIterator

from app.modules.chat.prompts import GENERAL_SYSTEM_PROMPT, wrap_untrusted_text
from app.modules.chat.skills.base import (
    BaseAgentSkill,
    SkillContext,
    StreamEvent,
    finished_event,
)


def _build_general_messages(ctx: SkillContext) -> list[dict]:
    system_parts = [GENERAL_SYSTEM_PROMPT]
    if ctx.tool_results:
        system_parts += ["", ctx.tool_results]
    messages: list[dict] = [{"role": "system", "content": "\n".join(system_parts)}]
    for message in ctx.history:
        messages.append({"role": message.role, "content": wrap_untrusted_text(message.content)})
    messages.append({"role": "user", "content": wrap_untrusted_text(ctx.content)})
    return messages


class GeneralSkill(BaseAgentSkill):
    skill_id = "general"
    display_name = "通用对话"
    supported_intents = ("GENERAL",)

    async def handle(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]:
        async for chunk in ctx.gateway.chat_completion_stream(
            messages=_build_general_messages(ctx), usage_type="CHAT"
        ):
            if chunk.delta:
                yield StreamEvent(event="delta", data={"content": chunk.delta})
            if chunk.finished and chunk.result is not None:
                yield finished_event(chunk.result)