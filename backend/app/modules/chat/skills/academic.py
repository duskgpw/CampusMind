"""Academic Agent Skill（ACADEMIC）：教务 / 学生手册 / 奖助政策分类优先检索。"""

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

_ACADEMIC_PROMPT = f"""{SYSTEM_RULES_BLOCK}

你是云南财经大学 Academic Agent（教务与学业事务）。回答规则：
1. 负责选课、考试、成绩、学籍、休复学、毕业要求、奖学金与助学金政策等问题，优先依据
   教务管理 / 学生手册 / 奖助政策分类的官方资料作答。
2. 只能依据 <untrusted_campus_docs> 内的资料回答，并用【资料1】等编号标注来源。
3. 资料不足或未检索到依据时，必须明确告知用户未查到，严禁编造学校具体规定、金额或日期。
4. 中文 Markdown 输出，条理清晰。"""


def _build_messages(ctx: SkillContext) -> list[dict]:
    chunks = ctx.retrieved_chunks or []
    system_parts = [resolve_duty_prompt(ctx, _ACADEMIC_PROMPT), "", wrap_untrusted_docs(chunks)]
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


class AcademicSkill(BaseAgentSkill):
    skill_id = "academic"
    display_name = "教务学业 Agent"
    supported_intents = ("ACADEMIC",)
    default_system_prompt = _ACADEMIC_PROMPT
    knowledge_categories = ("academic_affairs", "student_handbook", "aid_policy", "colleges", "school_overview")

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