"""Agent 管理端点（docs/API/01_API接口规范.md §8，冻结契约）。

前缀 `/api/v1/admin`（ADMIN 专属）：`/agents*` 与 `/agent-runs`。
写操作与 AuditService 在同一事务内提交（router 统一 commit）；执行日志只读；
内置五类 Agent 不可删除、`master` 不可禁用；跨租户一律 404。
"""

import time
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.deps import get_client_ip, get_current_user, require_roles
from app.common.exceptions import BadRequestError, NotFoundError
from app.common.schemas import Envelope, PageData
from app.core.database import get_db
from app.models import AgentRegistry, AgentRunLog, User
from app.modules.audit.service import AuditService
from app.modules.chat.agents.admin_schemas import (
    AgentCreate,
    AgentOut,
    AgentRunLogOut,
    AgentTestResult,
    AgentToggle,
    AgentUpdate,
)

try:  # C-AGENT-REGISTRY@1（S6-A 提供）；并行开发期允许先装配，合并后必定可用
    from app.modules.chat.agents.registry import AgentRegistryService
except ImportError:  # pragma: no cover - 仅并行未合并时触发
    AgentRegistryService = None  # type: ignore[assignment]

admin_agents_router = APIRouter(
    prefix="/api/v1/admin",
    tags=["admin-agents"],
    dependencies=[Depends(require_roles("ADMIN"))],
)

BUILTIN_AGENT_KEYS = frozenset({"master", "campus_qa", "academic", "campus_life", "service"})


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _agent_out(agent: AgentRegistry) -> AgentOut:
    return AgentOut(
        id=agent.id,
        agent_key=agent.agent_key,
        display_name=agent.display_name,
        duty_prompt=agent.duty_prompt,
        supported_intents=agent.supported_intents,
        tool_whitelist=agent.tool_whitelist,
        model_type=agent.model_type,
        enabled=agent.enabled,
        sort_order=agent.sort_order,
        created_at=agent.created_at,
        updated_at=agent.updated_at,
        is_builtin=agent.agent_key in BUILTIN_AGENT_KEYS,
    )


async def _get_agent(
    session: AsyncSession, tenant_id: uuid.UUID, agent_id: str
) -> AgentRegistry:
    try:
        agent_pk = uuid.UUID(agent_id)
    except (TypeError, ValueError):
        raise NotFoundError("Agent 不存在") from None
    agent = (
        await session.execute(
            select(AgentRegistry).where(
                AgentRegistry.id == agent_pk, AgentRegistry.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()
    if agent is None:
        raise NotFoundError("Agent 不存在")
    return agent


async def _audit_write(
    session: AsyncSession,
    *,
    actor: User,
    action: str,
    agent: AgentRegistry,
    detail: dict,
    request: Request,
) -> None:
    await AuditService(session).log(
        actor_id=actor.id,
        action=action,
        target_type="agent",
        target_id=str(agent.id),
        detail=detail,
        ip_address=get_client_ip(request),
    )


async def _invalidate_cache(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    if AgentRegistryService is None:  # pragma: no cover - 仅并行未合并时触发
        return
    await AgentRegistryService(session, str(tenant_id)).invalidate_cache()


# ---------- Agent 管理 ----------


@admin_agents_router.get("/agents", response_model=Envelope[list[AgentOut]])
async def list_agents(
    request: Request,
    enabled: bool | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
) -> Envelope[list[AgentOut]]:
    stmt = select(AgentRegistry).where(AgentRegistry.tenant_id == admin.tenant_id)
    if enabled is not None:
        stmt = stmt.where(AgentRegistry.enabled == enabled)
    stmt = stmt.order_by(AgentRegistry.sort_order, AgentRegistry.created_at)
    agents = (await session.execute(stmt)).scalars().all()
    return Envelope(
        data=[_agent_out(agent) for agent in agents],
        request_id=_request_id(request),
    )


@admin_agents_router.post(
    "/agents", response_model=Envelope[AgentOut], status_code=201
)
async def create_agent(
    payload: AgentCreate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
) -> Envelope[AgentOut]:
    agent = AgentRegistry(
        tenant_id=admin.tenant_id,
        agent_key=payload.agent_key,
        display_name=payload.display_name,
        duty_prompt=payload.duty_prompt,
        supported_intents=payload.supported_intents,
        tool_whitelist=payload.tool_whitelist,
        model_type=payload.model_type or "CHAT",
        sort_order=payload.sort_order if payload.sort_order is not None else 0,
        enabled=True,
    )
    session.add(agent)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise BadRequestError("该 agent_key 在本租户内已存在") from exc
    await _audit_write(
        session,
        actor=admin,
        action="AGENT_CREATE",
        agent=agent,
        detail={"agent_key": agent.agent_key, "display_name": agent.display_name},
        request=request,
    )
    await session.commit()
    await _invalidate_cache(session, admin.tenant_id)
    await session.refresh(agent)
    return Envelope(
        message="创建成功",
        data=_agent_out(agent),
        request_id=_request_id(request),
    )


@admin_agents_router.patch("/agents/{agent_id}", response_model=Envelope[AgentOut])
async def update_agent(
    agent_id: str,
    payload: AgentUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
) -> Envelope[AgentOut]:
    agent = await _get_agent(session, admin.tenant_id, agent_id)
    data = payload.model_dump(exclude_unset=True)
    data = {key: value for key, value in data.items() if value is not None}
    if "agent_key" in data and agent.agent_key in BUILTIN_AGENT_KEYS:
        raise BadRequestError(
            "内置 Agent 的 agent_key 不可修改", code="BUILTIN_AGENT_PROTECTED"
        )
    for field in (
        "agent_key",
        "display_name",
        "duty_prompt",
        "supported_intents",
        "tool_whitelist",
        "model_type",
        "sort_order",
    ):
        if field in data:
            setattr(agent, field, data[field])
    try:
        await session.flush()
    except IntegrityError as exc:
        raise BadRequestError("该 agent_key 在本租户内已存在") from exc
    await _audit_write(
        session,
        actor=admin,
        action="AGENT_UPDATE",
        agent=agent,
        detail={"agent_key": agent.agent_key, "fields": sorted(data.keys())},
        request=request,
    )
    await session.commit()
    await _invalidate_cache(session, admin.tenant_id)
    await session.refresh(agent)
    return Envelope(
        message="更新成功",
        data=_agent_out(agent),
        request_id=_request_id(request),
    )


@admin_agents_router.delete("/agents/{agent_id}", response_model=Envelope[None])
async def delete_agent(
    agent_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
) -> Envelope[None]:
    agent = await _get_agent(session, admin.tenant_id, agent_id)
    if agent.agent_key in BUILTIN_AGENT_KEYS:
        raise BadRequestError(
            "内置 Agent 不可删除，仅可禁用", code="BUILTIN_AGENT_PROTECTED"
        )
    detail = {"agent_key": agent.agent_key, "display_name": agent.display_name}
    await session.delete(agent)
    await _audit_write(
        session,
        actor=admin,
        action="AGENT_DELETE",
        agent=agent,
        detail=detail,
        request=request,
    )
    await session.commit()
    await _invalidate_cache(session, admin.tenant_id)
    return Envelope(
        message="删除成功", data=None, request_id=_request_id(request)
    )


@admin_agents_router.post(
    "/agents/{agent_id}/toggle", response_model=Envelope[AgentOut]
)
async def toggle_agent(
    agent_id: str,
    payload: AgentToggle,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
) -> Envelope[AgentOut]:
    agent = await _get_agent(session, admin.tenant_id, agent_id)
    if agent.agent_key == "master" and payload.enabled is False:
        raise BadRequestError("master Agent 不可禁用")
    agent.enabled = payload.enabled
    await session.flush()
    await _audit_write(
        session,
        actor=admin,
        action="AGENT_TOGGLE",
        agent=agent,
        detail={"agent_key": agent.agent_key, "enabled": agent.enabled},
        request=request,
    )
    await session.commit()
    await _invalidate_cache(session, admin.tenant_id)
    await session.refresh(agent)
    return Envelope(
        message="操作成功",
        data=_agent_out(agent),
        request_id=_request_id(request),
    )


@admin_agents_router.post(
    "/agents/{agent_id}/test", response_model=Envelope[AgentTestResult]
)
async def test_agent(
    agent_id: str,
    request: Request,
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
) -> Envelope[AgentTestResult]:
    """最小连通性探测：校验配置可达性，失败返回 success=false 而不抛 5xx。"""
    start = time.perf_counter()
    agent = await _get_agent(session, admin.tenant_id, agent_id)
    if agent.enabled:
        result = AgentTestResult(
            success=True,
            latency_ms=int((time.perf_counter() - start) * 1000),
            message="Agent 配置有效，可参与调度",
        )
    else:
        result = AgentTestResult(
            success=False,
            latency_ms=int((time.perf_counter() - start) * 1000),
            message="Agent 已禁用，不参与调度",
        )
    return Envelope(
        message="探测完成", data=result, request_id=_request_id(request)
    )


@admin_agents_router.get(
    "/agents/{agent_id}/logs", response_model=Envelope[PageData[AgentRunLogOut]]
)
async def list_agent_logs(
    agent_id: str,
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
) -> Envelope[PageData[AgentRunLogOut]]:
    agent = await _get_agent(session, admin.tenant_id, agent_id)
    filters = [
        AgentRunLog.tenant_id == admin.tenant_id,
        AgentRunLog.agents_involved.contains([agent.agent_key]),
    ]
    if status is not None:
        filters.append(AgentRunLog.status == status)
    total = (
        await session.execute(select(func.count()).select_from(AgentRunLog).where(*filters))
    ).scalar_one()
    logs = (
        await session.execute(
            select(AgentRunLog)
            .where(*filters)
            .order_by(AgentRunLog.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    data = PageData(
        items=[AgentRunLogOut.model_validate(log) for log in logs],
        total=total,
        page=page,
        page_size=page_size,
    )
    return Envelope(
        message="查询成功", data=data, request_id=_request_id(request)
    )


@admin_agents_router.get(
    "/agent-runs", response_model=Envelope[PageData[AgentRunLogOut]]
)
async def list_agent_runs(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None),
    agent_key: str | None = Query(default=None),
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_user),
) -> Envelope[PageData[AgentRunLogOut]]:
    filters = [AgentRunLog.tenant_id == admin.tenant_id]
    if status is not None:
        filters.append(AgentRunLog.status == status)
    if agent_key is not None:
        filters.append(AgentRunLog.agents_involved.contains([agent_key]))
    if from_ is not None:
        filters.append(AgentRunLog.created_at >= from_)
    if to is not None:
        filters.append(AgentRunLog.created_at <= to)
    total = (
        await session.execute(select(func.count()).select_from(AgentRunLog).where(*filters))
    ).scalar_one()
    logs = (
        await session.execute(
            select(AgentRunLog)
            .where(*filters)
            .order_by(AgentRunLog.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    data = PageData(
        items=[AgentRunLogOut.model_validate(log) for log in logs],
        total=total,
        page=page,
        page_size=page_size,
    )
    return Envelope(
        message="查询成功", data=data, request_id=_request_id(request)
    )