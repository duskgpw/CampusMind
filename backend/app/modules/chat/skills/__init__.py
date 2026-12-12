"""Skill 装配（ARCHITECTURE.md §四）：内置 Skill 注册、agent_key/意图解析入口。

OUT_OF_SCOPE_PRIVATE 为确定性拦截 Skill（不调用上游模型、不消耗当日额度），
随注册表以模块级单例提供。五类业务 Agent 通过 agent_key 映射到对应 Skill 实现；
V1.1 新增 6 个内置 Agent（C-AGENT-SIX@1），无 DB 种子时以 `DEFAULT_AGENT_TOOLS`
默认白名单 + 内置 `default_system_prompt` 解析，DB 行存在时由 `build_skill` 以
`duty_prompt`/`tool_whitelist`/`model_type` 覆盖（仍无 DB 行也能解析）。

解析顺序（C-AGENT-REGISTRY@1）：DB 注册行 → 内置 agent_key（4 旧键 + 6 新键）→
`_SKILL_BY_INTENT` 兜底；全部未命中返回 `None`，调用方不得因未命中抛异常。
`hybrid` 是意图键，不进 `_SKILL_BY_AGENT_KEY`。

模块导入即触发工具注册（幂等），保证 `import app.main` 后 `TOOL_REGISTRY` 非空。
"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chat.agents.registry import AgentRegistryDTO
from app.modules.chat.prompts import OUT_OF_SCOPE_REPLY
from app.modules.chat.skills.academic import AcademicSkill
from app.modules.chat.skills.base import (
    BaseAgentSkill,
    SkillContext,
    SkillRegistry,
    StreamEvent,
)
from app.modules.chat.skills.business_execution import BusinessExecutionSkill
from app.modules.chat.skills.campus_life import CampusLifeSkill
from app.modules.chat.skills.campus_rag import CampusRagSkill
from app.modules.chat.skills.configurable import ConfigurableToolSkill, DutyPromptSkill
from app.modules.chat.skills.general import GeneralSkill
from app.modules.chat.skills.hybrid import HybridSkill
from app.modules.chat.skills.knowledge_agent import KnowledgeAgentSkill
from app.modules.chat.skills.personal_assistant import PersonalAssistantSkill
from app.modules.chat.skills.service import ServiceSkill
from app.modules.chat.skills.student_agent import StudentAgentSkill
from app.modules.chat.skills.task_planning import TaskPlanningSkill
from app.modules.chat.skills.teacher_agent import TeacherAgentSkill
from app.modules.chat.tools.runtime import ensure_tools_registered


class OutOfScopePrivateSkill(BaseAgentSkill):
    """OUT_OF_SCOPE_PRIVATE：确定性拦截说明暂未接入个人隐私业务库并给出官方查询渠道指引。"""

    skill_id = "out_of_scope_private"
    display_name = "隐私业务拦截"
    supported_intents = ("OUT_OF_SCOPE_PRIVATE",)

    async def handle(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(event="delta", data={"content": OUT_OF_SCOPE_REPLY})
        yield StreamEvent(
            event="finished",
            data={
                "model_name": None,
                "is_fallback": False,
                "prompt_tokens": 0,
                "completion_tokens": 0,
            },
        )


# 共享单例（Skill 无状态，可复用）
_CAMPUS_RAG = CampusRagSkill()
_HYBRID = HybridSkill()
_GENERAL = GeneralSkill()
_OUT_OF_SCOPE = OutOfScopePrivateSkill()
_ACADEMIC = AcademicSkill()
_CAMPUS_LIFE = CampusLifeSkill()
_SERVICE = ServiceSkill()

# V1.1 六 Agent（C-AGENT-SIX@1）：默认职责提示词 + DEFAULT_AGENT_TOOLS 白名单
_PERSONAL_ASSISTANT = PersonalAssistantSkill()
_STUDENT_AGENT = StudentAgentSkill()
_TEACHER_AGENT = TeacherAgentSkill()
_KNOWLEDGE_AGENT = KnowledgeAgentSkill()
_TASK_PLANNING = TaskPlanningSkill()
_BUSINESS_EXECUTION = BusinessExecutionSkill()

_V11_AGENT_SKILLS: tuple[BaseAgentSkill, ...] = (
    _PERSONAL_ASSISTANT,
    _STUDENT_AGENT,
    _TEACHER_AGENT,
    _KNOWLEDGE_AGENT,
    _TASK_PLANNING,
    _BUSINESS_EXECUTION,
)

# agent_key（agent_registry）→ Skill 实现（campus_qa 沿用既有 CampusRagSkill）
_SKILL_BY_AGENT_KEY: dict[str, BaseAgentSkill] = {
    "campus_qa": _CAMPUS_RAG,
    "academic": _ACADEMIC,
    "campus_life": _CAMPUS_LIFE,
    "service": _SERVICE,
    # V1.1 六 Agent：无 DB 种子时同样可解析，种子落库后 DB 参数优先
    "personal_assistant": _PERSONAL_ASSISTANT,
    "student_agent": _STUDENT_AGENT,
    "teacher_agent": _TEACHER_AGENT,
    "knowledge_agent": _KNOWLEDGE_AGENT,
    "task_planning": _TASK_PLANNING,
    "business_execution": _BUSINESS_EXECUTION,
}

# 意图 → Skill 兜底（注册表无可用 Agent 时）
_SKILL_BY_INTENT: dict[str, BaseAgentSkill] = {
    "CAMPUS_RAG": _CAMPUS_RAG,
    "GENERAL_CAMPUS": _CAMPUS_RAG,
    "SERVICE_GUIDE": _SERVICE,
    "ACADEMIC": _ACADEMIC,
    "CAMPUS_LIFE": _CAMPUS_LIFE,
    "HYBRID": _HYBRID,
    "GENERAL": _GENERAL,
    "OUT_OF_SCOPE_PRIVATE": _OUT_OF_SCOPE,
}

_registry = SkillRegistry()
for _skill in (
    _CAMPUS_RAG,
    _HYBRID,
    _GENERAL,
    _OUT_OF_SCOPE,
    _ACADEMIC,
    _CAMPUS_LIFE,
    _SERVICE,
    *_V11_AGENT_SKILLS,
):
    _registry.register(_skill)

# 启动链注册（C-TOOL-REGISTRY@1）：skills 在 chat 编排链上被导入，这里确保
# `import app.main` 后 TOOL_REGISTRY 已装配全部公共/个人工具（幂等）。
ensure_tools_registered()


def get_skill_registry() -> SkillRegistry:
    return _registry


def get_skill_for_agent(agent_key: str) -> BaseAgentSkill | None:
    """按 agent_registry.agent_key 解析内置 Skill 实现（未内置返回 None）。"""
    return _SKILL_BY_AGENT_KEY.get(agent_key)


def get_skill_for_intent(intent_type: str) -> BaseAgentSkill | None:
    """按意图解析兜底 Skill（注册表无可调度 Agent 时使用）。"""
    return _SKILL_BY_INTENT.get(intent_type)


def _skill_for_intents(intents: tuple[str, ...] | list[str]) -> BaseAgentSkill | None:
    for intent in intents or ():
        skill = _SKILL_BY_INTENT.get(str(intent))
        if skill is not None:
            return skill
    return None


def _skill_for_intent_key(agent_key: str) -> BaseAgentSkill | None:
    key = (agent_key or "").strip()
    if not key:
        return None
    return _SKILL_BY_INTENT.get(key) or _SKILL_BY_INTENT.get(key.upper())


def build_skill(dto: AgentRegistryDTO | None, *, agent_key: str | None = None) -> BaseAgentSkill | None:
    """按 DB 注册行装配 Skill；`dto` 为空时退回内置/意图兜底。未命中返回 None。"""
    key = (dto.agent_key if dto is not None else agent_key) or ""
    if dto is None:
        builtin = _SKILL_BY_AGENT_KEY.get(key)
        if builtin is not None:
            return builtin
        return _skill_for_intent_key(key)

    builtin = _SKILL_BY_AGENT_KEY.get(key)
    intents = dto.supported_intents or (builtin.supported_intents if builtin else ())
    categories = getattr(builtin, "knowledge_categories", None)
    default_prompt = getattr(builtin, "default_system_prompt", None)

    if dto.tool_whitelist:
        return ConfigurableToolSkill(
            agent_key=key,
            duty_prompt=dto.duty_prompt,
            tool_whitelist=dto.tool_whitelist,
            model_type=dto.model_type,
            supported_intents=intents,
            display_name=dto.display_name or (builtin.display_name if builtin else key),
            knowledge_categories=categories,
            default_system_prompt=default_prompt,
            include_guide_context=key == "service",
        )

    # 无白名单：安全降级为「内置 Skill + DB 职责覆盖」，不装配任何工具
    if builtin is not None:
        return DutyPromptSkill(builtin, dto.duty_prompt)
    fallback = _skill_for_intents(intents) or _skill_for_intent_key(key)
    if fallback is not None:
        return DutyPromptSkill(fallback, dto.duty_prompt)
    if dto.duty_prompt.strip():
        return ConfigurableToolSkill(
            agent_key=key,
            duty_prompt=dto.duty_prompt,
            tool_whitelist=(),
            model_type=dto.model_type,
            supported_intents=intents,
            display_name=dto.display_name or key,
            knowledge_categories=categories,
            default_system_prompt=default_prompt,
            include_guide_context=key == "service",
        )
    return None


async def resolve_skill(
    agent_key: str,
    *,
    session: AsyncSession | None = None,
    tenant_id: str | None = None,
) -> BaseAgentSkill | None:
    """三级解析入口：DB → 内置键（4 旧键 + V1.1 六 Agent）→ 意图兜底；未命中返回 None。"""
    dto: AgentRegistryDTO | None = None
    if session is not None and tenant_id is not None:
        from app.modules.chat.agents.registry import AgentRegistryService

        dto = await AgentRegistryService(session, tenant_id).get_dto_by_key(agent_key)
    return build_skill(dto, agent_key=agent_key)