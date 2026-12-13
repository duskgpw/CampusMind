"""Wave2 P1-04：自定义 Agent 可执行、/test 真探测、多 Agent 文档配额与个人库检索。

覆盖：
- 管理端新建自定义 Agent 后经 `resolve_skill`（DB 优先）真实参与调度，改提示词即时生效；
- `POST /agents/{id}/test` 真实区分禁用 / 无可用模型 / 工具未注册 / endpoint 可达；
- 多 Agent 合并文档配额 6→12（单 Agent 仍为 RETRIEVAL_TOP_K）；
- personal_assistant 在个人域意图（非公共检索意图）下可检索个人知识库。
"""

import uuid

import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.core.security import encrypt_api_key, mask_api_key
from app.models import AgentRegistry, AiModelConfig, PersonalDocument, PersonalKnowledgeChunk, Tenant
from app.modules.chat.agents import orchestrator as orchestrator_module
from app.modules.chat.agents.orchestrator import AgentOrchestrator
from app.modules.chat.agents.registry import AgentRegistryService
from app.modules.chat.intent_router import IntentDecision
from app.modules.chat.models import Conversation
from app.modules.knowledge.retriever import RetrievedChunk
from tests.conftest import admin_headers, insert_user

pytestmark = pytest.mark.anyio

_UNIT_VEC = [1.0] + [0.0] * (settings.EMBEDDING_DIM - 1)


async def _tenant_id(session) -> uuid.UUID:
    return (await session.execute(select(Tenant).where(Tenant.code == "ynufe"))).scalar_one().id


async def _make_context(session):
    tenant_id = await _tenant_id(session)
    user = await insert_user(session, email=f"wave2-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT")
    conversation = Conversation(tenant_id=tenant_id, user_id=user.id, title="wave2-agent")
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return tenant_id, user, conversation


async def _new_orchestrator(session, tenant_id, user, conversation):
    from app.modules.ai_gateway.gateway import LLMGateway

    gateway = LLMGateway(session, str(tenant_id), user_id=str(user.id))
    return AgentOrchestrator(
        session=session,
        tenant_id=str(tenant_id),
        user=user,
        conversation=conversation,
        gateway=gateway,
    )


async def _seed_custom_agent(session, tenant_id, *, key: str, duty_prompt: str) -> AgentRegistry:
    agent = AgentRegistry(
        tenant_id=tenant_id,
        agent_key=key,
        display_name=f"{key} Agent",
        duty_prompt=duty_prompt,
        supported_intents=["CAMPUS_RAG"],
        tool_whitelist=["kb_search"],
        model_type="CHAT",
        enabled=True,
        sort_order=10,
    )
    session.add(agent)
    await session.commit()
    await session.refresh(agent)
    await AgentRegistryService(session, str(tenant_id)).invalidate_cache()
    return agent


# ---------- P1-04：自定义 Agent 经 resolve_skill 真实参与调度 ----------


async def test_custom_agent_joins_dispatch_and_prompt_change_takes_effect(db_session, mock_llm):
    tenant_id, user, conversation = await _make_context(db_session)
    agent = await _seed_custom_agent(
        db_session, tenant_id, key="campus_tutor", duty_prompt="你是校园导师，回答需引用校规。"
    )
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)

    intent = IntentDecision("CAMPUS_RAG", "学生证补办", agents=["campus_tutor"])
    plan = await orchestrator.resolve_plan(intent, intent.rewritten_query)
    assert plan.agents == ["campus_tutor"]
    assert plan.items[0][1].skill_id == "campus_tutor"
    assert "你是校园导师" in plan.items[0][1].system_prompt()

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
    text = "".join(event.data.get("content", "") for event in events if event.event == "delta")
    assert text
    assert orchestrator.last_status == "SUCCESS"
    assert orchestrator.last_agents_involved == ["campus_tutor"]

    # 管理端改 duty_prompt：resolve_skill 单行实时读取，下一次调度立即生效
    await db_session.execute(
        update(AgentRegistry)
        .where(AgentRegistry.id == agent.id)
        .values(duty_prompt="你是改版校园导师，回答先给结论。")
    )
    await db_session.commit()
    plan = await orchestrator.resolve_plan(intent, intent.rewritten_query)
    assert "你是改版校园导师" in plan.items[0][1].system_prompt()


# ---------- P1-04：/test 真实探测 ----------


async def _create_agent_via_api(client, headers, *, key: str, tools: list[str]) -> dict:
    resp = await client.post(
        "/api/v1/admin/agents",
        json={
            "agent_key": key,
            "display_name": f"{key} Agent",
            "duty_prompt": f"{key} duty",
            "supported_intents": ["CAMPUS_RAG"],
            "tool_whitelist": tools,
            "model_type": "CHAT",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def _insert_model_config(db_session, tenant_id, base_url: str) -> AiModelConfig:
    plain_key = "sk-wave2-probe"
    config = AiModelConfig(
        tenant_id=tenant_id,
        name="probe-chat",
        model_type="CHAT",
        provider="openai_compatible",
        base_url=base_url,
        model_name="probe-model",
        encrypted_api_key=encrypt_api_key(plain_key),
        api_key_preview=mask_api_key(plain_key),
        priority_role="PRIMARY",
    )
    db_session.add(config)
    await db_session.commit()
    await db_session.refresh(config)
    return config


async def test_agent_test_probe_reports_distinct_failures(
    client, db_session, monkeypatch, llm_http_mock
):
    tenant_id = await _tenant_id(db_session)
    _, headers = await admin_headers(db_session)

    missing_model = await _create_agent_via_api(client, headers, key="probe_no_model", tools=["kb_search"])
    resp = await client.post(
        f"/api/v1/admin/agents/{missing_model['id']}/test", headers=headers
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["success"] is False
    assert "无可用模型配置" in data["message"]
    assert isinstance(data["latency_ms"], int)

    bad_tool = await _create_agent_via_api(
        client, headers, key="probe_bad_tool", tools=["not_registered_tool"]
    )
    resp = await client.post(f"/api/v1/admin/agents/{bad_tool['id']}/test", headers=headers)
    data = resp.json()["data"]
    assert data["success"] is False
    assert "未注册工具" in data["message"] and "not_registered_tool" in data["message"]

    disabled = await _create_agent_via_api(client, headers, key="probe_disabled", tools=["kb_search"])
    resp = await client.post(
        f"/api/v1/admin/agents/{disabled['id']}/toggle",
        json={"enabled": False},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    resp = await client.post(f"/api/v1/admin/agents/{disabled['id']}/test", headers=headers)
    data = resp.json()["data"]
    assert data["success"] is False and "已禁用" in data["message"]

    # endpoint 可达（本机 mock 上游放行）+ 模型启用 + 工具全部注册 → success=True
    monkeypatch.setenv("NET_GUARD_ALLOW_HOSTS", "127.0.0.1")
    await _insert_model_config(db_session, tenant_id, llm_http_mock["base"])
    ok_agent = await _create_agent_via_api(client, headers, key="probe_ok", tools=["kb_search"])
    resp = await client.post(f"/api/v1/admin/agents/{ok_agent['id']}/test", headers=headers)
    data = resp.json()["data"]
    assert data["success"] is True, data["message"]
    assert "probe-chat" in data["message"]


async def test_v11_builtin_agent_cannot_be_deleted(client, db_session):
    tenant_id = await _tenant_id(db_session)
    _, headers = await admin_headers(db_session)
    agent = await _create_agent_via_api(client, headers, key="personal_assistant", tools=["kb_search"])
    assert agent["is_builtin"] is True

    resp = await client.delete(f"/api/v1/admin/agents/{agent['id']}", headers=headers)
    assert resp.status_code == 400, resp.text
    assert resp.json()["code"] == "BUILTIN_AGENT_PROTECTED"
    assert (
        await db_session.execute(
            select(AgentRegistry).where(AgentRegistry.tenant_id == tenant_id,
                                        AgentRegistry.agent_key == "personal_assistant")
        )
    ).scalar_one_or_none() is not None


# ---------- P1-04：多 Agent 合并文档配额 6→12 ----------


def test_multi_agent_merge_doc_quota_is_twelve():
    assert orchestrator_module._MULTI_AGENT_MERGE_TOP_K == 12
    assert settings.RETRIEVAL_TOP_K == 6

    chunks = [
        RetrievedChunk(
            chunk_id=f"c{index}",
            document_id=f"doc-{index}",
            content=f"片段{index}",
            chunk_index=0,
            similarity=0.9 - index * 0.01,
            title=f"文档{index}",
            source_url=None,
            publisher=None,
            published_at=None,
        )
        for index in range(20)
    ]
    assert len(AgentOrchestrator._merge_chunks(chunks)) == settings.RETRIEVAL_TOP_K
    merged = AgentOrchestrator._merge_chunks(
        chunks, top_k=orchestrator_module._MULTI_AGENT_MERGE_TOP_K
    )
    assert len(merged) == 12


# ---------- P1-04：personal_assistant 个人库检索 ----------


async def _seed_personal_doc(session, user) -> PersonalDocument:
    document = PersonalDocument(
        tenant_id=user.tenant_id,
        owner_id=user.id,
        document_name="我的学习笔记",
        file_name="notes.txt",
        file_ext="txt",
        file_size_bytes=32,
        file_hash_sha256="a" * 64,
        storage_path=f"personal/{user.id}/notes.txt",
        processing_status="ready",
        chunk_count=1,
    )
    session.add(document)
    await session.flush()
    session.add(
        PersonalKnowledgeChunk(
            tenant_id=user.tenant_id,
            owner_id=user.id,
            document_id=document.id,
            chunk_index=0,
            content="我的笔记：学生证补办需先在线上预约，再持身份证到学生处。",
            embedding=_UNIT_VEC,
        )
    )
    await session.commit()
    await session.refresh(document)
    return document


async def test_personal_assistant_retrieves_personal_library_on_personal_intent(
    db_session, mock_llm
):
    tenant_id, user, conversation = await _make_context(db_session)
    document = await _seed_personal_doc(db_session, user)
    orchestrator = await _new_orchestrator(db_session, tenant_id, user, conversation)

    from app.modules.chat.skills import get_skill_for_agent

    intent = IntentDecision("GENERAL", "我的学习计划：整理学生证补办笔记", agents=["personal_assistant"])
    chunks = await orchestrator._retrieve(
        intent,
        intent.rewritten_query,
        get_skill_for_agent("personal_assistant"),
        session=db_session,
        gateway=orchestrator._gateway,
    )
    assert chunks
    assert chunks[0].scope == "PERSONAL"
    assert chunks[0].document_id == str(document.id)