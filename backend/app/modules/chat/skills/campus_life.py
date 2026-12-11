"""Campus Life Agent Skill（CAMPUS_LIFE）：生活服务分类优先检索。"""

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

_CAMPUS_LIFE_PROMPT = f"""{SYSTEM_RULES_BLOCK}

你是云南财经大学 Campus Life Agent（校园生活服务）。回答规则：
1. 负责食堂、宿舍、网络、校历、场馆开放、校园卡等生活服务问题，优先依据生活服务分类资料作答。
2. 只能依据 <untrusted_campus_docs> 内的资料回答，并用【资料1】等编号标注来源。
3. 未检索到依据时必须明确说明未查到，严禁编造作息、电话或日期等具体信息。
4. 中文 Markdown 输出，简明实用。"""


def _build_messages(ctx: SkillContext) -> list[dict]:
    chunks = ctx.retrieved_chunks or []
    system_parts = [resolve_duty_prompt(ctx, _CAMPUS_LIFE_PROMPT), "", wrap_untrusted_docs(chunks)]
    if not chunks:
        system_parts += ["", NO_EVIDENCE_INSTRUCTION]
    else:
        system_parts += ["", PARTIAL_EVIDENCE_INSTRUCTION]
    if ctx.tool_results:
        system_parts += ["", ctx.tool_results]
    messages: list[dict] = [
        {"role": "system", "content": "\n".join(system_parts)},
        *wrap_history_messages(ctx.history),
        {"role": "user", "content": wrap_untrusted_text(ctx.content)},
    ]
    return messages


class CampusLifeSkill(BaseAgentSkill):
    skill_id = "campus_life"
    display_name = "校园生活 Agent"
    supported_intents = ("CAMPUS_LIFE",)
    default_system_prompt = _CAMPUS_LIFE_PROMPT
    knowledge_categories = ("life_service", "student_handbook", "service_guides")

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