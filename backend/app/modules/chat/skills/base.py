"""AgentSkill 抽象基座（ARCHITECTURE.md §7.3）：SkillContext / StreamEvent / BaseAgentSkill / SkillRegistry。

Skill 产出 StreamEvent 流（citations/delta/finished）；meta/done/error 帧由 service 编排层
统一构造，Skill 不感知 SSE 传输细节。`finished` 为内部事件（携带模型用量元信息），不透传客户端。
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from app.modules.chat.intent_router import IntentDecision
from app.modules.chat.models import Conversation, Message
from app.modules.chat.prompts import group_chunks_by_document
from app.modules.guides.models import ServiceGuide
from app.modules.users.models import User


@dataclass
class SkillContext:
    """单次对话请求的技能执行上下文。"""

    session: Any                          # AsyncSession
    tenant_id: str
    user: User
    conversation: Conversation
    content: str                          # 当前用户问题原文
    intent: IntentDecision
    history: list[Message]                # 最近 4 轮消息，时间正序
    retrieved_chunks: list[Any] = field(default_factory=list)   # list[RetrievedChunk]
    guide_context: ServiceGuide | None = None
    tool_results: str | None = None       # <tool_results> 段（无命中为 None）
    gateway: Any = None                   # LLMGateway
    # C-ORCH-CONTEXT@1：SEQUENTIAL 第 N 步的前序输出映射 {前序 agent_key: answer}；
    # SINGLE/PARALLEL 与首步为空字典
    prior_outputs: dict[str, str] = field(default_factory=dict)
    # 用户授权上下文（仅 is_active 偏好 + is_confirmed 记忆），缺省为空
    authorized_context: str | None = None


@dataclass
class StreamEvent:
    """技能内部事件流：event ∈ {citations, delta, finished}。"""

    event: str
    data: dict


def build_citations(chunks: list) -> list[dict]:
    """按 document_id 聚合去重引用来源，分配与 <doc index> 1:1 对应的 1-based 序号。"""
    citations: list[dict] = []
    for doc_index, doc_id, doc_chunks in group_chunks_by_document(chunks):
        first = doc_chunks[0]
        body = getattr(first, "content", None) or ""
        item = {
            "index": doc_index,
            "document_id": doc_id,
            "title": first.title,
            "publisher": first.publisher,
            "published_at": first.published_at.isoformat() if first.published_at else None,
            "source_url": first.source_url,
            "snippet": body[:120] + "…" if len(body) > 120 else body,
        }
        scope = getattr(first, "scope", None)
        if scope in ("PUBLIC", "PERSONAL"):
            item["scope"] = scope
        citations.append(item)
    return citations


def finished_event(result: Any) -> StreamEvent:
    """将网关 LLMResult 折叠为内部 finished 事件（供编排层落库与 done 帧使用）。"""
    return StreamEvent(
        event="finished",
        data={
            "model_name": result.model_name,
            "is_fallback": result.is_fallback,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
            "finish_reason": getattr(result, "finish_reason", None),
        },
    )


class BaseAgentSkill:
    """可插拔技能抽象：按 supported_intents 声明可处理的意图集合。"""

    skill_id: str = ""
    display_name: str = ""
    supported_intents: tuple[str, ...] = ()

    async def handle(self, ctx: SkillContext) -> AsyncIterator[StreamEvent]:
        raise NotImplementedError


class SkillRegistry:
    """技能注册表：按意图解析技能，未命中时回退通用对话。"""

    def __init__(self) -> None:
        self._skills: dict[str, BaseAgentSkill] = {}

    def register(self, skill: BaseAgentSkill) -> None:
        self._skills[skill.skill_id] = skill

    def resolve(self, intent_type: str) -> BaseAgentSkill:
        for skill in self._skills.values():
            if intent_type in skill.supported_intents:
                return skill
        return self._skills["general"]