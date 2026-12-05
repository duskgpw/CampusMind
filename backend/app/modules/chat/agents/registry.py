"""Agent 注册与发现服务（C-AGENT-REGISTRY@1）。

从 `agent_registry` 表加载启用 Agent（enabled=true，按 sort_order），按意图解析可处理
Agent（Master 不参与解析）。进程级只读缓存按 tenant 维度保存，管理端写操作后由 S6-B 调用
`invalidate_cache()` 刷新。
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chat.agent_models import AgentRegistry

logger = logging.getLogger(__name__)

# 进程级只读缓存：tenant_id -> 启用 Agent 列表（仅缓存非空结果，避免“先空后种”读到陈旧空表）
_enabled_cache: dict[str, list[AgentRegistry]] = {}


class AgentRegistryService:
    def __init__(self, session: AsyncSession, tenant_id: str) -> None:
        self._session = session
        self._tenant_id = str(tenant_id)

    async def list_enabled(self) -> list[AgentRegistry]:
        cached = _enabled_cache.get(self._tenant_id)
        if cached is not None:
            return list(cached)
        rows = (
            (
                await self._session.execute(
                    select(AgentRegistry)
                    .where(
                        AgentRegistry.tenant_id == self._tenant_id,
                        AgentRegistry.enabled.is_(True),
                    )
                    .order_by(AgentRegistry.sort_order, AgentRegistry.created_at)
                )
            )
            .scalars()
            .all()
        )
        result = list(rows)
        if result:
            _enabled_cache[self._tenant_id] = result
        return result

    async def resolve(self, intent_type: str) -> list[AgentRegistry]:
        """返回支持该意图的启用 Agent 列表（Master 不在内，按 sort_order）。"""
        agents = await self.list_enabled()
        return [
            agent
            for agent in agents
            if agent.agent_key != "master"
            and intent_type in (agent.supported_intents or [])
        ]

    async def get_by_key(self, agent_key: str) -> AgentRegistry | None:
        return (
            await self._session.execute(
                select(AgentRegistry).where(
                    AgentRegistry.tenant_id == self._tenant_id,
                    AgentRegistry.agent_key == agent_key,
                )
            )
        ).scalar_one_or_none()

    async def invalidate_cache(self) -> None:
        _enabled_cache.pop(self._tenant_id, None)