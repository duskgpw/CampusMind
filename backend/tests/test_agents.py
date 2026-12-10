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
from app.modules.chat.skills import OutOfScopePrivateSkill, get_skill_for_agent
from app.modules.chat.skills.base import BaseAgentSkill, StreamEvent
from app.modules.guides.models import ServiceGuide
from app.models import Tenant
from app.core.config import settings
from app.modules.knowledge.models import KnowledgeCategory, KnowledgeChunk, KnowledgeDocument
from app.modules.knowledge.retriever import KnowledgeRetriever, RetrievedChunk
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


async def test_orchestrator_general_intent_forces_general_skill(db_session):
    """GENERAL 意图即使上游 JSON 误带 agents，也必须固定走 general（Q20 回归）。"""
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)

    plan = await orchestrator.resolve_plan(
        IntentDecision("GENERAL", "写 45 分钟教案", agents=["academic"]),
        "写 45 分钟教案",
    )
    assert plan.agents == ["general"]
    assert plan.execution_mode == "SINGLE"
    assert plan.items[0][0] == "general"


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

# ---------- P1-01：并行双分类检索会话隔离 ----------


def _unit_vec() -> list[float]:
    return [1.0] + [0.0] * (settings.EMBEDDING_DIM - 1)


async def _seed_category_doc(session, tenant_id, user, code: str, title: str):
    category = KnowledgeCategory(tenant_id=tenant_id, name=title, code=code)
    session.add(category)
    await session.flush()
    document = KnowledgeDocument(
        tenant_id=tenant_id,
        category_id=category.id,
        title=title,
        file_name=f"{code}.txt",
        file_ext="txt",
        file_size_bytes=16,
        file_hash_sha256="0" * 64,
        storage_path=f"/tmp/{code}.txt",
        publisher="测试发布部门",
        processing_status="READY",
        effective_status="ACTIVE",
        uploaded_by=user.id,
        chunk_count=1,
    )
    session.add(document)
    await session.flush()
    session.add(
        KnowledgeChunk(
            tenant_id=tenant_id,
            document_id=document.id,
            chunk_index=0,
            content=f"{title}：补办学生证需持身份证到学生处办理。",
            embedding=_unit_vec(),
        )
    )
    await session.commit()
    return document.id


class _RecordingSession:
    """仅记录 execute 是否被调用，返回空结果集。"""

    def __init__(self) -> None:
        self.calls = 0

    async def execute(self, stmt):
        self.calls += 1

        class _Result:
            def all(self_inner):
                return []

        return _Result()


class _ForbiddenSession:
    async def execute(self, stmt):
        raise AssertionError("_search_categories 不得使用共享 self._session")


async def test_search_categories_uses_passed_session(db_session):
    tenant_id, user, conversation = await _make_context(db_session)
    orchestrator = AgentOrchestrator(
        session=_ForbiddenSession(),
        tenant_id=str(tenant_id),
        user=user,
        conversation=conversation,
        gateway=LLMGateway(db_session, str(tenant_id), user_id=str(user.id)),
    )
    recording = _RecordingSession()
    result = await orchestrator._search_categories(
        _unit_vec(), ("academic_affairs",), recording
    )
    assert recording.calls == 1
    assert result == []


async def test_orchestrator_parallel_dual_category_isolation(db_session, mock_llm, monkeypatch):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    academic_doc = await _seed_category_doc(
        db_session, tenant_id, user, "academic_affairs", "教务文档"
    )
    service_doc = await _seed_category_doc(
        db_session, tenant_id, user, "service_guides", "办事指南"
    )
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)

    captured_sessions: list = []
    original_search = AgentOrchestrator._search_categories

    async def _spy(self, embedding, categories, session):
        captured_sessions.append(session)
        return await original_search(self, embedding, categories, session)

    monkeypatch.setattr(AgentOrchestrator, "_search_categories", _spy)

    intent = IntentDecision(
        "SERVICE_GUIDE", "补办学生证需要什么材料",
        agents=["academic", "service"], execution_mode="PARALLEL",
    )
    plan = await orchestrator.resolve_plan(intent, intent.rewritten_query)
    events = [
        event
        async for event in orchestrator.execute(
            plan, intent=intent, content=intent.rewritten_query, history=[],
            guide_context=None, tool_results=None,
        )
    ]

    # 两路分类检索均使用各自独立 session（非共享 self._session），不发生并发会话冲突
    assert len(captured_sessions) == 2
    assert all(s is not orchestrator._session for s in captured_sessions)
    assert len({id(s) for s in captured_sessions}) == 2

    # 两路均返回：合并后的引用同时包含两个分类的文档，且两端均产出 delta
    cited = {
        c["document_id"]
        for event in events if event.event == "citations"
        for c in event.data.get("citations", [])
    }
    assert {str(academic_doc), str(service_doc)} <= cited
    assert any(event.event == "delta" for event in events)
    assert set(orchestrator.last_agents_involved) == {"academic", "service"}


# ---------- P1-02：禁用 Agent 降级 GENERAL ----------


async def test_resolve_plan_disabled_agent_falls_back_to_general(db_session):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    await db_session.execute(
        update(AgentRegistry)
        .where(
            AgentRegistry.tenant_id == tenant_id,
            AgentRegistry.agent_key == "academic",
        )
        .values(enabled=False)
    )
    await db_session.commit()
    await AgentRegistryService(db_session, str(tenant_id)).invalidate_cache()

    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    plan = await orchestrator.resolve_plan(
        IntentDecision("ACADEMIC", "选课规则"), "选课规则"
    )
    assert plan.agents == ["general"]
    assert plan.items[0][1].skill_id == "general"


# ---------- P1-03：顺序全失败判 FAILED ----------


class _FailingSkill(BaseAgentSkill):
    def __init__(self, skill_id: str) -> None:
        self.skill_id = skill_id
        self.display_name = skill_id
        self.supported_intents = ()

    async def handle(self, ctx):
        raise RuntimeError("upstream unavailable")
        yield StreamEvent(event="delta", data={"content": "unreachable"})


async def test_orchestrator_sequential_all_failed(db_session, mock_llm, monkeypatch):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    original_lookup = orchestrator_module.get_skill_for_agent
    monkeypatch.setattr(
        orchestrator_module,
        "get_skill_for_agent",
        lambda key: _FailingSkill(key) if key in ("academic", "service") else original_lookup(key),
    )

    intent = IntentDecision(
        "SERVICE_GUIDE", "选课流程材料",
        agents=["academic", "service"], execution_mode="SEQUENTIAL",
    )
    plan = await orchestrator.resolve_plan(intent, intent.rewritten_query)
    collected: list[StreamEvent] = []
    with pytest.raises(AiProviderUnavailableError):
        async for event in orchestrator.execute(
            plan, intent=intent, content=intent.rewritten_query, history=[],
            guide_context=None, tool_results=None,
        ):
            collected.append(event)

    assert not any(event.event == "delta" for event in collected)
    assert orchestrator.last_status == "FAILED"

    await db_session.commit()
    log = (
        await db_session.execute(select(AgentRunLog).where(AgentRunLog.tenant_id == tenant_id))
    ).scalars().all()[-1]
    assert log.status == "FAILED"
    assert log.error_code == "AGENT_ERROR"


# ---------- P2-01：整任务超时 ----------


class _SleeperSkill(BaseAgentSkill):
    def __init__(self, skill_id: str) -> None:
        self.skill_id = skill_id
        self.display_name = skill_id
        self.supported_intents = ()

    async def handle(self, ctx):
        await asyncio.sleep(0.2)
        yield StreamEvent(event="delta", data={"content": "late"})


async def test_orchestrator_task_timeout(db_session, mock_llm, monkeypatch):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    monkeypatch.setattr(orchestrator_module, "AGENT_TIMEOUT_SECONDS", 5.0)
    monkeypatch.setattr(orchestrator_module, "TASK_TIMEOUT_SECONDS", 0.15)
    original_lookup = orchestrator_module.get_skill_for_agent
    monkeypatch.setattr(
        orchestrator_module,
        "get_skill_for_agent",
        lambda key: _SleeperSkill(key) if key in ("academic", "service") else original_lookup(key),
    )

    intent = IntentDecision(
        "SERVICE_GUIDE", "选课流程材料",
        agents=["academic", "service"], execution_mode="SEQUENTIAL",
    )
    plan = await orchestrator.resolve_plan(intent, intent.rewritten_query)
    with pytest.raises(AiProviderUnavailableError):
        async for _ in orchestrator.execute(
            plan, intent=intent, content=intent.rewritten_query, history=[],
            guide_context=None, tool_results=None,
        ):
            pass

    assert orchestrator.last_status == "FAILED"
    await db_session.commit()
    log = (
        await db_session.execute(select(AgentRunLog).where(AgentRunLog.tenant_id == tenant_id))
    ).scalars().all()[-1]
    assert log.status == "FAILED"
    assert log.error_code == "TASK_TIMEOUT"

# ---------- R2-P1-01：注册表非空时隐私意图仍走确定性拦截 ----------


async def test_out_of_scope_private_respected_when_registry_nonempty(db_session):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)  # 生产等价：enabled 注册表非空
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)

    assert await orchestrator._registry.list_enabled()  # 前提：注册表非空

    plan = await orchestrator.resolve_plan(
        IntentDecision("OUT_OF_SCOPE_PRIVATE", "查我的成绩"), "查我的成绩"
    )
    assert plan.agents == ["out_of_scope_private"]
    assert plan.execution_mode == "SINGLE"
    assert plan.items[0][0] == "out_of_scope_private"
    assert isinstance(plan.items[0][1], OutOfScopePrivateSkill)
    assert plan.items[0][1].skill_id == "out_of_scope_private"


# ---------- R2-P2-01：全失败日志经独立事务持久化（主事务回滚后仍可见） ----------


async def test_failed_run_log_persisted_independently(db_session, mock_llm, monkeypatch):
    from app.core.database import SessionLocal

    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    original_lookup = orchestrator_module.get_skill_for_agent
    monkeypatch.setattr(
        orchestrator_module,
        "get_skill_for_agent",
        lambda key: _FailingSkill(key) if key in ("academic", "service") else original_lookup(key),
    )

    intent = IntentDecision(
        "SERVICE_GUIDE", "选课流程材料",
        agents=["academic", "service"], execution_mode="SEQUENTIAL",
    )
    plan = await orchestrator.resolve_plan(intent, intent.rewritten_query)
    with pytest.raises(AiProviderUnavailableError):
        async for _ in orchestrator.execute(
            plan, intent=intent, content=intent.rewritten_query, history=[],
            guide_context=None, tool_results=None,
        ):
            pass

    assert orchestrator.last_status == "FAILED"
    assert orchestrator.last_log is not None
    task_id = orchestrator.last_log.task_id

    # 模拟 chat 层捕获异常后未提交主 session（主事务回滚不应吞掉失败日志）
    await db_session.rollback()

    async with SessionLocal() as verify_session:
        log = (
            await verify_session.execute(
                select(AgentRunLog).where(
                    AgentRunLog.tenant_id == tenant_id,
                    AgentRunLog.task_id == task_id,
                )
            )
        ).scalar_one()
    assert str(log.task_id) == str(task_id)
    assert log.status == "FAILED"
    assert log.error_code == "AGENT_ERROR"
# ---------- C-RETRIEVAL-GATE@1：分类优先检索的质量门 ----------


def _stub_chunk(chunk_id: str, similarity: float, content: str = "测试检索内容") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=f"doc-{chunk_id}",
        content=content,
        chunk_index=0,
        similarity=similarity,
        title=f"标题-{chunk_id}",
        source_url=None,
        publisher="测试部门",
        published_at=None,
    )


async def test_retrieval_gate_merges_full_search_when_category_weak(
    db_session, mock_llm, monkeypatch
):
    tenant_id, user, conversation = await _make_context(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    skill = get_skill_for_agent("academic")
    weak = [_stub_chunk("c1", 0.55), _stub_chunk("c2", 0.50)]

    async def fake_categories(embedding, categories, session):
        return weak

    async def fake_search(self, *, query_embedding, top_k=None, min_score=None):
        return [_stub_chunk("c2", 0.50), _stub_chunk("c3", 0.70)]

    monkeypatch.setattr(orchestrator, "_search_categories", fake_categories)
    monkeypatch.setattr(KnowledgeRetriever, "search", fake_search)

    chunks = await orchestrator._retrieve(
        IntentDecision("ACADEMIC", "补办学生证"),
        "补办学生证",
        skill,
        session=db_session,
        gateway=orchestrator._gateway,
    )
    # 弱命中不短路：分类 + 全库合并去重后按相似度降序
    assert [chunk.chunk_id for chunk in chunks] == ["c3", "c1", "c2"]


async def test_retrieval_gate_short_circuits_on_strong_category(
    db_session, mock_llm, monkeypatch
):
    tenant_id, user, conversation = await _make_context(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    skill = get_skill_for_agent("academic")
    strong = [_stub_chunk("c1", 0.70), _stub_chunk("c2", 0.62)]

    async def fake_categories(embedding, categories, session):
        return strong

    async def forbidden_search(self, *, query_embedding, top_k=None, min_score=None):
        raise AssertionError("强命中不得回退全库检索")

    monkeypatch.setattr(orchestrator, "_search_categories", fake_categories)
    monkeypatch.setattr(KnowledgeRetriever, "search", forbidden_search)

    chunks = await orchestrator._retrieve(
        IntentDecision("ACADEMIC", "补办学生证"),
        "补办学生证",
        skill,
        session=db_session,
        gateway=orchestrator._gateway,
    )
    assert [chunk.chunk_id for chunk in chunks] == ["c1", "c2"]


# ---------- C-GUIDE-EVIDENCE@1：办事指南业务表入检索 ----------


async def test_retrieve_service_falls_back_to_guides(db_session, mock_llm, monkeypatch):
    tenant_id, user, conversation = await _make_context(db_session)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    db_session.add(
        ServiceGuide(
            tenant_id=tenant_id,
            title="学生证补办指南",
            category="教务办事",
            department="学生处",
            summary="补办学生证需携带身份证",
            process_content="到学生处提交申请，3 个工作日领取新证。",
            status="PUBLISHED",
            created_by=user.id,
        )
    )
    db_session.add(
        ServiceGuide(
            tenant_id=tenant_id,
            title="校园网开户指南",
            category="生活服务",
            department="网络中心",
            summary="校园网账号开通说明",
            process_content="携带校园卡到网络中心办理开户。",
            status="PUBLISHED",
            created_by=user.id,
        )
    )
    await db_session.commit()

    async def empty_categories(embedding, categories, session):
        return []

    async def empty_search(self, *, query_embedding, top_k=None, min_score=None):
        return []

    monkeypatch.setattr(orchestrator, "_search_categories", empty_categories)
    monkeypatch.setattr(KnowledgeRetriever, "search", empty_search)

    chunks = await orchestrator._retrieve(
        IntentDecision("SERVICE_GUIDE", "学生证丢了怎么补办"),
        "学生证丢了怎么补办",
        get_skill_for_agent("service"),
        session=db_session,
        gateway=orchestrator._gateway,
    )
    assert chunks
    assert len(chunks) <= 3
    assert chunks[0].chunk_id.startswith("guide:")
    assert chunks[0].similarity == 0.50
    assert chunks[0].publisher == "学生处"
    assert "补办学生证需携带身份证" in chunks[0].content
    assert "3 个工作日" in chunks[0].content


# ---------- C-MASTER-MERGE@1：多 Agent 单次流式汇总 ----------


def _spy_stream(monkeypatch, calls: list[dict]) -> None:
    original = LLMGateway.chat_completion_stream

    def spy(self, **kwargs):
        calls.append(
            {"usage_type": kwargs.get("usage_type"), "max_tokens": kwargs.get("max_tokens")}
        )
        return original(self, **kwargs)

    monkeypatch.setattr(LLMGateway, "chat_completion_stream", spy)


async def _run_two_agent_plan(db_session):
    tenant_id, user, conversation = await _make_context(db_session)
    await _seed_agents(db_session)
    await _seed_category_doc(db_session, tenant_id, user, "academic_affairs", "学生证补办")
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)
    intent = IntentDecision(
        "SERVICE_GUIDE",
        "学生证补办流程需要什么材料",
        agents=["academic", "service"],
        execution_mode="SEQUENTIAL",
    )
    plan = await orchestrator.resolve_plan(intent, intent.rewritten_query)
    events = [
        event
        async for event in orchestrator.execute(
            plan,
            intent=intent,
            content=intent.rewritten_query,
            history=[],
            guide_context=None,
            tool_results=None,
        )
    ]
    return orchestrator, events


async def test_multi_agent_master_single_stream_and_usage(db_session, mock_llm, monkeypatch):
    calls: list[dict] = []
    _spy_stream(monkeypatch, calls)

    orchestrator, events = await _run_two_agent_plan(db_session)

    sub_calls = [call for call in calls if call["usage_type"] == "CHAT_SUBAGENT"]
    master_calls = [call for call in calls if call["usage_type"] == "CHAT"]
    assert len(sub_calls) == 2
    # 契约是「上限」而非定值：子 Agent <=350，Master <=800（阶段7 TC-R1 裁决：保障多 Agent 不截断）
    assert all(call["max_tokens"] is not None and call["max_tokens"] <= 350 for call in sub_calls)
    assert len(master_calls) == 1  # Master 只发起一次整合调用
    assert master_calls[0]["max_tokens"] is not None and master_calls[0]["max_tokens"] <= 800

    names = [event.event for event in events]
    assert names.index("citations") < names.index("delta")
    citations = next(event for event in events if event.event == "citations").data["citations"]
    assert [item["index"] for item in citations] == list(range(1, len(citations) + 1))

    finished = next(event for event in events if event.event == "finished").data
    # 子调用 2 次 + Master 1 次，每次 20/12
    assert finished["prompt_tokens"] == 60
    assert finished["completion_tokens"] == 36
    assert finished["model_name"] == "mock-model"
    assert orchestrator.last_status == "SUCCESS"


async def test_multi_agent_master_failure_uses_deterministic_merge(
    db_session, mock_llm, monkeypatch
):
    original = LLMGateway.chat_completion_stream

    def flaky(self, **kwargs):
        if kwargs.get("usage_type") == "CHAT":
            async def boom():
                raise AiProviderUnavailableError("master down")
                yield  # pragma: no cover

            return boom()
        return original(self, **kwargs)

    monkeypatch.setattr(LLMGateway, "chat_completion_stream", flaky)

    orchestrator, events = await _run_two_agent_plan(db_session)

    text = "".join(event.data.get("content", "") for event in events if event.event == "delta")
    assert text
    assert "补充说明（" in text
    assert text.count("# 学生证") <= 1
    assert orchestrator.last_status == "PARTIAL"


# ---------- 阶段7 TC-R1~TC-R4 专项回归测试 ----------


def test_citation_numbering_aligned_across_prompt_single_and_multi_agent():
    from app.modules.chat.prompts import wrap_untrusted_docs
    from app.modules.chat.skills.base import build_citations

    chunks = [
        RetrievedChunk("c1", "doc-a", "A段一", 0, 0.9, "文档A", "https://a.example", "教务处", None),
        RetrievedChunk("c2", "doc-a", "A段二", 1, 0.85, "文档A", "https://a.example", "教务处", None),
        RetrievedChunk("c3", "doc-b", "B段一", 0, 0.8, "文档B", "https://b.example", "学生处", None),
    ]
    xml = wrap_untrusted_docs(chunks)
    assert xml.count("<doc ") == 2
    assert 'index="1"' in xml and 'index="2"' in xml
    assert "A段一\n...\nA段二" in xml

    single = build_citations(chunks)
    multi = AgentOrchestrator._numbered_citations(chunks)
    assert single == multi
    assert [(item["index"], item["document_id"]) for item in single] == [(1, "doc-a"), (2, "doc-b")]


def test_skill_category_coverage_and_q25_private_route():
    from app.modules.chat.intent_router import quick_route
    from app.modules.chat.prompts import PARTIAL_EVIDENCE_INSTRUCTION, wrap_history_messages
    from app.modules.chat.skills.base import SkillContext
    from app.modules.chat.skills.campus_rag import _build_campus_messages

    assert "colleges" in get_skill_for_agent("academic").knowledge_categories
    assert "service_guides" in get_skill_for_agent("campus_life").knowledge_categories
    assert "life_service" in get_skill_for_agent("service").knowledge_categories

    assert quick_route("帮我查一下我期末各科成绩，以及我在班里的 GPA 排名。") == "OUT_OF_SCOPE_PRIVATE"
    assert quick_route("课程不及格后如何补考和重修？GPA 是如何折算的？") != "OUT_OF_SCOPE_PRIVATE"
    assert (
        quick_route(
            "我是大二会计专业的学生，想参加学科竞赛，同时想申请奖学金，绩点大概需要达到什么水平？"
        )
        != "OUT_OF_SCOPE_PRIVATE"
    )

    conv = Conversation(id=uuid.uuid4(), tenant_id=uuid.uuid4(), user_id=uuid.uuid4(), title="t")
    dummy_user = type("U", (), {"id": uuid.uuid4()})()
    ctx = SkillContext(
        session=None,
        tenant_id=str(conv.tenant_id),
        user=dummy_user,
        conversation=conv,
        content="学分要求",
        intent=IntentDecision("CAMPUS_RAG", "学分要求"),
        history=[],
        retrieved_chunks=[_stub_chunk("c1", 0.72)],
    )
    msgs = _build_campus_messages(ctx)
    assert PARTIAL_EVIDENCE_INSTRUCTION in msgs[0]["content"]

    wrapped_hist = wrap_history_messages([
        type("M", (), {"role": "user", "content": "休学要什么条件"})(),
        type("M", (), {"role": "assistant", "content": "需提供申请表"})(),
    ])
    assert "<untrusted_campus_docs>" in wrapped_hist[0]["content"]
    assert wrapped_hist[1]["content"] == "需提供申请表"


async def test_chat_non_stream_exposes_agents(client, db_session, mock_llm):
    await _seed_agents(db_session)
    await seed_quota_policy(db_session, role="STUDENT")
    await register_user(client, "agents_nonstream@test.edu")
    headers = await login_headers(client, "agents_nonstream@test.edu")
    conv = (
        await client.post("/api/v1/conversations", json={"title": "t"}, headers=headers)
    ).json()["data"]

    resp = await client.post(
        f"/api/v1/conversations/{conv['id']}/messages",
        json={"content": "转专业怎么办理", "stream": False},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["agents"] == ["academic", "service"]
