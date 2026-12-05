"""Skill 装配（ARCHITECTURE.md §四）：内置 Skill 注册、agent_key/意图解析入口。

OUT_OF_SCOPE_PRIVATE 为确定性拦截 Skill（不调用上游模型、不消耗当日额度），
随注册表以模块级单例提供。五类业务 Agent 通过 agent_key 映射到对应 Skill 实现。
"""

from collections.abc import AsyncIterator

from app.modules.chat.prompts import OUT_OF_SCOPE_REPLY
from app.modules.chat.skills.academic import AcademicSkill
from app.modules.chat.skills.base import (
    BaseAgentSkill,
    SkillContext,
    SkillRegistry,
    StreamEvent,
)
from app.modules.chat.skills.campus_life import CampusLifeSkill
from app.modules.chat.skills.campus_rag import CampusRagSkill
from app.modules.chat.skills.general import GeneralSkill
from app.modules.chat.skills.hybrid import HybridSkill
from app.modules.chat.skills.service import ServiceSkill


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

# agent_key（agent_registry）→ Skill 实现（campus_qa 沿用既有 CampusRagSkill）
_SKILL_BY_AGENT_KEY: dict[str, BaseAgentSkill] = {
    "campus_qa": _CAMPUS_RAG,
    "academic": _ACADEMIC,
    "campus_life": _CAMPUS_LIFE,
    "service": _SERVICE,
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
for _skill in (_CAMPUS_RAG, _HYBRID, _GENERAL, _OUT_OF_SCOPE, _ACADEMIC, _CAMPUS_LIFE, _SERVICE):
    _registry.register(_skill)


def get_skill_registry() -> SkillRegistry:
    return _registry


def get_skill_for_agent(agent_key: str) -> BaseAgentSkill | None:
    """按 agent_registry.agent_key 解析内置 Skill 实现（未内置返回 None）。"""
    return _SKILL_BY_AGENT_KEY.get(agent_key)


def get_skill_for_intent(intent_type: str) -> BaseAgentSkill | None:
    """按意图解析兜底 Skill（注册表无可调度 Agent 时使用）。"""
    return _SKILL_BY_INTENT.get(intent_type)