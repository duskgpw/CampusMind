"""Agent 注册与发现服务（C-AGENT-REGISTRY@1）。

从 `agent_registry` 表加载启用 Agent（enabled=true，按 sort_order），按意图解析可处理
Agent（Master 不参与解析）。进程级只读缓存按 tenant 维度保存，管理端写操作后由 S6-B 调用
`invalidate_cache()` 刷新。

`duty_prompt`/`tool_whitelist` 属于运行期行为参数，`resolve_skill` 直接单行查询 DB
（不走列表缓存），保证管理端修改后立即生效。
"""

import logging

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.chat.agent_models import AgentRegistry

if TYPE_CHECKING:  # pragma: no cover - 仅类型标注，避免 skills ↔ agents 模块级循环导入
    from app.modules.chat.skills.base import BaseAgentSkill

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AgentRegistryDTO:
    """启用 Agent 的只读快照：跨会话/跨请求复用缓存时不携带 detached ORM 实例。"""

    agent_key: str
    display_name: str
    supported_intents: tuple[str, ...]
    sort_order: int
    enabled: bool
    duty_prompt: str = ""
    tool_whitelist: tuple[str, ...] = ()
    model_type: str = "CHAT"
    allowed_roles: tuple[str, ...] = ()


def _string_tuple(values) -> tuple[str, ...]:
    return tuple(str(value) for value in (values or ()) if isinstance(value, (str, int)))


def _to_dto(row: AgentRegistry) -> AgentRegistryDTO:
    return AgentRegistryDTO(
        agent_key=row.agent_key,
        display_name=row.display_name,
        supported_intents=_string_tuple(row.supported_intents),
        sort_order=int(row.sort_order or 0),
        enabled=bool(row.enabled),
        duty_prompt=str(row.duty_prompt or ""),
        tool_whitelist=_string_tuple(row.tool_whitelist),
        model_type=str(row.model_type or "CHAT"),
        allowed_roles=_string_tuple(row.allowed_roles),
    )


# 进程级只读缓存：tenant_id -> 启用 Agent DTO 列表（仅缓存非空结果，避免“先空后种”读到陈旧空表）
_enabled_cache: dict[str, list[AgentRegistryDTO]] = {}


async def resolve_skill(
    agent_key: str,
    *,
    session: AsyncSession | None = None,
    tenant_id: str | None = None,
    registry: "AgentRegistryService | None" = None,
) -> "BaseAgentSkill | None":
    """三级解析：DB 行 → 4 内置 agent_key → `_SKILL_BY_INTENT` 兜底。

    未命中返回 `None`（调用方不得抛异常）。`hybrid` 只是意图键，不在内置 agent_key 映射内。
    """
    # 延迟导入：skills 包在模块级依赖本模块的 DTO，反向模块级导入会形成循环。
    from app.modules.chat.skills import build_skill

    dto: AgentRegistryDTO | None = None
    service = registry
    if service is None and session is not None and tenant_id is not None:
        service = AgentRegistryService(session, tenant_id)
    if service is not None:
        dto = await service.get_dto_by_key(agent_key)
    return build_skill(dto, agent_key=agent_key)


class AgentRegistryService:
    def __init__(self, session: AsyncSession, tenant_id: str) -> None:
        self._session = session
        self._tenant_id = str(tenant_id)

    async def list_enabled(self) -> list[AgentRegistryDTO]:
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
        result = [_to_dto(row) for row in rows]
        if result:
            _enabled_cache[self._tenant_id] = result
        return result

    async def resolve(self, intent_type: str) -> list[AgentRegistryDTO]:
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

    async def get_dto_by_key(self, agent_key: str) -> AgentRegistryDTO | None:
        """单行实时读取（不读列表缓存）：保证 duty_prompt/tool_whitelist 修改即时生效。"""
        row = await self.get_by_key(agent_key)
        return None if row is None else _to_dto(row)

    async def resolve_skill(self, agent_key: str) -> "BaseAgentSkill | None":
        """本租户视角下的三级解析入口（供编排层使用）。"""
        return await resolve_skill(agent_key, registry=self)

    async def invalidate_cache(self) -> None:
        _enabled_cache.pop(self._tenant_id, None)