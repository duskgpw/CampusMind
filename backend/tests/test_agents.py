"""Agent 注册、调度编排与执行日志测试（S6-A / C-AGENT-REGISTRY@1）。

覆盖：注册表加载/意图解析/缓存失效；单 Agent、顺序、并行三种执行模式；agent_run_logs
落库（agents_involved/execution_mode/status）；有限自主单 Agent 超时降级；SSE meta.agents
与 done.agents_involved 可选字段。
"""

import asyncio
import json
import uuid

import pytest
from sqlalchemy import select, update

from app.common.exceptions import AiProviderUnavailableError
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.chat.agent_models import AgentRegistry, AgentRunLog
from app.modules.chat.agents import orchestrator as orchestrator_module
from app.modules.chat.agents.orchestrator import (
    MAX_AGENT_ROUNDS,
    MAX_PARALLEL_AGENTS,
    AgentOrchestrator,
)
from app.modules.chat.agents.registry import AgentRegistryService
from app.modules.chat.intent_router import IntentDecision
from app.modules.chat.models import Conversation
from app.modules.chat.skills.base import BaseAgentSkill, StreamEvent
from app.models import Tenant
from tests.conftest import insert_user, login_headers, register_user, seed_quota_policy

pytestmark = pytest.mark.anyio

_AGENT_SEEDS = [
    (
        "master", "Master Agent", 0,
        ["CAMPUS_RAG", "GENERAL_CAMPUS", "ACADEMIC", "CAMPUS_LIFE", "SERVICE_GUIDE",
         "HYBRID", "GENERAL", "OUT_OF_SCOPE_PRIVATE"],
    ),
    ("campus_qa", "Campus QA Agent", 1, ["CAMPUS_RAG", "GENERAL_CAMPUS"]),
    ("academic", "Academic Agent", 2, ["ACADEMIC"]),
    ("campus_life", "Campus Life Agent", 3, ["CAMPUS_LIFE"]),
    ("service", "Service Agent", 4, ["SERVICE_GUIDE"]),
]


async def _tenant_id(session):
    tenant = (await session.execute(select(Tenant).where(Tenant.code == "ynufe"))).scalar_one()
    return tenant.id


async def _seed_agents(session):
    tenant_id = await _tenant_id(session)
    for key, name, order, intents in _AGENT_SEEDS:
        session.add(
            AgentRegistry(
                tenant_id=tenant_id,
                agent_key=key,
                display_name=name,
                duty_prompt=f"{name} duty prompt",
                supported_intents=intents,
                tool_whitelist=[],
                model_type="CHAT",
                enabled=True,
                sort_order=order,
            )
        )
    await session.commit()
    await AgentRegistryService(session, str(tenant_id)).invalidate_cache()
    return tenant_id


async def _make_context(session):
    tenant_id = await _tenant_id(session)
    user = await insert_user(
        session, email=f"agent-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )
    conversation = Conversation(tenant_id=tenant_id, user_id=user.id, title="agent-test")
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return tenant_id, user, conversation


async def _new_orchestrator(session, tenant_id, user, conversation):
    gateway = LLMGateway(session, str(tenant_id), user_id=str(user.id))
    return AgentOrchestrator(
        session=session,
        tenant_id=str(tenant_id),
        user=user,
        conversation=conversation,
        gateway=gateway,
    )


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        name = None
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:"):].strip())
        payload = {}
        if data_lines:
            try:
                payload = json.loads("\n".join(data_lines))
            except json.JSONDecodeError:
                payload = {"raw": "\n".join(data_lines)}
        events.append((name or "message", payload))
    return events


# ---------- 有限自主常量 ----------


async def test_limited_autonomy_constants():
    assert orchestrator_module.MAX_AGENT_ROUNDS == 3
    assert orchestrator_module.AGENT_TIMEOUT_SECONDS == 20
    assert orchestrator_module.TASK_TIMEOUT_SECONDS == 30
    assert orchestrator_module.MAX_TOOL_CALLS == 3
    assert orchestrator_module.MAX_PARALLEL_AGENTS == 2


# ---------- 注册表服务 ----------


async def test_registry_list_resolve_get_and_cache(db_session):
    tenant_id = await _seed_agents(db_session)
    service = AgentRegistryService(db_session, str(tenant_id))

    enabled = await service.list_enabled()
    assert [a.agent_key for a in enabled] == [
        "master", "campus_qa", "academic", "campus_life", "service"
    ]

    academic = await service.resolve("ACADEMIC")
    assert [a.agent_key for a in academic] == ["academic"]  # Master 不参与解析
    service_agents = await service.resolve("SERVICE_GUIDE")
    assert [a.agent_key for a in service_agents] == ["service"]

    row = await service.get_by_key("academic")
    assert row is not None and row.display_name == "Academic Agent"

    # 缓存命中：DB 变更未失效前仍返回旧快照
    await db_session.execute(
        update(AgentRegistry)
        .where(AgentRegistry.tenant_id == tenant_id, AgentRegistry.agent_key == "academic")
        .values(enabled=False)
    )
    await db_session.commit()
    still_cached = await service.list_enabled()
    assert "academic" in [a.agent_key for a in still_cached]

    await service.invalidate_cache()
    fresh = await service.list_enabled()
    assert "academic" not in [a.agent_key for a in fresh]


# ---------- 计划解析（单 / 顺序 / 并行） ----------


async def test_orchestrator_resolve_plan_modes(db_session):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)

    single = await orchestrator.resolve_plan(
        IntentDecision("ACADEMIC", "选课规则"), "选课规则"
    )
    assert single.agents == ["academic"] and single.execution_mode == "SINGLE"

    sequential = await orchestrator.resolve_plan(
        IntentDecision(
            "SERVICE_GUIDE", "选课流程材料",
            agents=["academic", "service"], execution_mode="SEQUENTIAL",
        ),
        "选课流程材料",
    )
    assert sequential.agents == ["academic", "service"]
    assert sequential.execution_mode == "SEQUENTIAL"

    parallel = await orchestrator.resolve_plan(
        IntentDecision(
            "CAMPUS_LIFE", "x",
            agents=["campus_life", "academic", "service"], execution_mode="PARALLEL",
        ),
        "x",
    )
    assert parallel.execution_mode == "PARALLEL"
    assert len(parallel.agents) == MAX_PARALLEL_AGENTS  # 并行上限裁剪
    assert len(parallel.agents) <= MAX_AGENT_ROUNDS


# ---------- 执行与日志落库 ----------


async def test_orchestrator_single_execute_writes_log(db_session, mock_llm):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    intent = IntentDecision("ACADEMIC", "选课规则")
    plan = await orchestrator.resolve_plan(intent, "选课规则")

    events = [
        event
        async for event in orchestrator.execute(
            plan, intent=intent, content="选课规则", history=[],
            guide_context=None, tool_results=None,
        )
    ]
    names = [e.event for e in events]
    assert "delta" in names and "finished" in names
    assert orchestrator.last_execution_mode == "SINGLE"
    assert orchestrator.last_agents_involved == ["academic"]
    assert orchestrator.last_status == "SUCCESS"

    await db_session.commit()
    logs = (
        await db_session.execute(select(AgentRunLog).where(AgentRunLog.tenant_id == tenant_id))
    ).scalars().all()
    assert len(logs) == 1
    log = logs[0]
    assert log.agents_involved == ["academic"]
    assert log.execution_mode == "SINGLE"
    assert log.route_decision == "ACADEMIC"
    assert log.status == "SUCCESS"
    assert log.result_summary and len(log.result_summary) <= 500
    assert "暂未检索到" not in log.result_summary  # 摘要不含正文


async def test_orchestrator_sequential_execute(db_session, mock_llm):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    intent = IntentDecision(
        "SERVICE_GUIDE", "选课流程需要什么材料",
        agents=["academic", "service"], execution_mode="SEQUENTIAL",
    )
    plan = await orchestrator.resolve_plan(intent, intent.rewritten_query)

    events = [
        event
        async for event in orchestrator.execute(
            plan, intent=intent, content=intent.rewritten_query, history=[],
            guide_context=None, tool_results=None,
        )
    ]
    assert any(e.event == "delta" for e in events)
    assert orchestrator.last_execution_mode == "SEQUENTIAL"
    assert set(orchestrator.last_agents_involved) == {"academic", "service"}

    await db_session.commit()
    log = (
        await db_session.execute(select(AgentRunLog).where(AgentRunLog.tenant_id == tenant_id))
    ).scalars().all()[-1]
    assert log.execution_mode == "SEQUENTIAL"
    assert set(log.agents_involved) == {"academic", "service"}
    assert log.status == "SUCCESS"


async def test_orchestrator_parallel_execute(db_session, mock_llm):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    intent = IntentDecision(
        "CAMPUS_LIFE", "食堂与选课",
        agents=["campus_life", "academic"], execution_mode="PARALLEL",
    )
    plan = await orchestrator.resolve_plan(intent, intent.rewritten_query)

    events = [
        event
        async for event in orchestrator.execute(
            plan, intent=intent, content=intent.rewritten_query, history=[],
            guide_context=None, tool_results=None,
        )
    ]
    assert any(e.event == "delta" for e in events)
    assert orchestrator.last_execution_mode == "PARALLEL"
    assert set(orchestrator.last_agents_involved) == {"campus_life", "academic"}

    await db_session.commit()
    log = (
        await db_session.execute(select(AgentRunLog).where(AgentRunLog.tenant_id == tenant_id))
    ).scalars().all()[-1]
    assert log.execution_mode == "PARALLEL"
    assert set(log.agents_involved) == {"campus_life", "academic"}


# ---------- 有限自主：单 Agent 超时 ----------


class _SlowSkill(BaseAgentSkill):
    skill_id = "academic"
    display_name = "Slow"
    supported_intents = ("ACADEMIC",)

    async def handle(self, ctx):
        await asyncio.sleep(5)
        yield StreamEvent(event="delta", data={"content": "late"})


async def test_orchestrator_agent_timeout(db_session, mock_llm, monkeypatch):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)

    monkeypatch.setattr(orchestrator_module, "AGENT_TIMEOUT_SECONDS", 0.05)
    original_lookup = orchestrator_module.get_skill_for_agent
    monkeypatch.setattr(
        orchestrator_module,
        "get_skill_for_agent",
        lambda key: _SlowSkill() if key == "academic" else original_lookup(key),
    )

    intent = IntentDecision("ACADEMIC", "选课规则")
    plan = await orchestrator.resolve_plan(intent, "选课规则")
    with pytest.raises(AiProviderUnavailableError):
        async for _ in orchestrator.execute(
            plan, intent=intent, content="选课规则", history=[],
            guide_context=None, tool_results=None,
        ):
            pass

    await db_session.commit()
    log = (
        await db_session.execute(select(AgentRunLog).where(AgentRunLog.tenant_id == tenant_id))
    ).scalars().all()[-1]
    assert log.status == "FAILED"
    assert log.error_code == "AGENT_TIMEOUT"


# ---------- SSE 集成：meta.agents / done.agents_involved ----------


async def test_chat_sse_exposes_agents_and_logs(client, db_session, mock_llm):
    await _seed_agents(db_session)
    await seed_quota_policy(db_session, role="STUDENT")
    await register_user(client, "agents_sse@test.edu")
    headers = await login_headers(client, "agents_sse@test.edu")
    conv = (
        await client.post("/api/v1/conversations", json={"title": "t"}, headers=headers)
    ).json()["data"]

    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        json={"content": "选课规则有哪些", "stream": True},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    events = _parse_sse(resp.text)
    names = [name for name, _ in events]
    assert names[0] == "meta" and names[-1] == "done"

    meta = dict(events)["meta"]
    assert meta["agents"] == ["academic"]
    done = dict(events)["done"]
    assert done["agents_involved"] == ["academic"]

    tenant_id = await _tenant_id(db_session)
    logs = (
        await db_session.execute(select(AgentRunLog).where(AgentRunLog.tenant_id == tenant_id))
    ).scalars().all()
    assert logs
    log = logs[-1]
    assert log.execution_mode == "SINGLE"
    assert log.agents_involved == ["academic"]
    assert log.status == "SUCCESS"