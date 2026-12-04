"""Skill 装配（ARCHITECTURE.md §7.3）：内置四类 Skill 注册与意图解析入口。

OUT_OF_SCOPE_PRIVATE 为确定性拦截 Skill（不调用上游模型、不消耗当日额度），
随注册表以模块级单例提供。
"""

from collections.abc import AsyncIterator

from app.modules.chat.prompts import OUT_OF_SCOPE_REPLY
from app.modules.chat.skills.base import (
    BaseAgentSkill,
    SkillContext,
    SkillRegistry,
    StreamEvent,
)
from app.modules.chat.skills.campus_rag import CampusRagSkill
from app.modules.chat.skills.general import GeneralSkill
from app.modules.chat.skills.hybrid import HybridSkill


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


_registry = SkillRegistry()
_registry.register(CampusRagSkill())
_registry.register(HybridSkill())
_registry.register(GeneralSkill())
_registry.register(OutOfScopePrivateSkill())


def get_skill_registry() -> SkillRegistry:
    return _registry