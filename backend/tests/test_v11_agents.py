"""V1.1 Agent 底座契约（T3/T4/T5）。

- REQ-AGENT-01/05：DB `duty_prompt` 修改后 `get_dto_by_key` 立即生效；三级解析
  （DB → 4 内置键 → intent 兜底，未知返回 None）；内置默认 prompt 与 `ctx.duty_prompt` 覆盖。
- REQ-AGENT-02/03：`SkillContext.prior_outputs` 顺序注入、读工具并行与超时配置不变式。
- REQ-AGENT-04：`LLMResult.tool_calls` 非流式解析与流式分片按 index 拼接。
- REQ-BASE-03：`agent_run_logs.message_id` 回填真实消息 ID。
"""

import asyncio
import json
import uuid
from dataclasses import replace

import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.core.security import encrypt_api_key
from app.models import (
    AgentRegistry,
    AgentRunLog,
    AiModelConfig,
    Conversation,
    Message,
    Tenant,
    User,
)
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.chat.agents import orchestrator as orchestrator_module
from app.modules.chat.agents.orchestrator import (
    AgentOrchestrator,
    AgentPlan,
    _SubagentGateway,
)
from app.modules.chat.agents.registry import (
    AgentRegistryDTO,
    AgentRegistryService,
    resolve_skill,
)
from app.modules.chat.intent_router import IntentDecision
from app.modules.chat.skills import (
    AcademicSkill,
    CampusLifeSkill,
    CampusRagSkill,
    ServiceSkill,
    build_skill,
    get_skill_for_agent,
)
from app.modules.chat.skills.base import BaseAgentSkill, SkillContext, StreamEvent
from app.modules.chat.skills.configurable import DutyPromptSkill
from tests.conftest import insert_user

pytestmark = pytest.mark.anyio

_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "kb_search",
            "description": "检索校园知识库",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
        },
    }
]


async def _tenant(session) -> Tenant:
    return (
        await session.execute(select(Tenant).where(Tenant.code == "ynufe"))
    ).scalar_one()


async def _make_context(session, *, email: str | None = None):
    tenant = await _tenant(session)
    user = await insert_user(
        session, email=email or f"v11-agent-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )
    conversation = Conversation(tenant_id=tenant.id, user_id=user.id, title="v11-agent")
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return tenant, user, conversation


async def _seed_agent(session, tenant_id, *, key: str, duty_prompt: str, intents, whitelist=()):
    session.add(
        AgentRegistry(
            tenant_id=tenant_id,
            agent_key=key,
            display_name=f"{key} display",
            duty_prompt=duty_prompt,
            supported_intents=list(intents),
            tool_whitelist=list(whitelist),
            model_type="CHAT",
            allowed_roles=["STUDENT"],
            enabled=True,
            sort_order=1,
        )
    )
    await session.commit()
    await AgentRegistryService(session, str(tenant_id)).invalidate_cache()


def _new_orchestrator(session, tenant, user, conversation) -> AgentOrchestrator:
    return AgentOrchestrator(
        session=session,
        tenant_id=str(tenant.id),
        user=user,
        conversation=conversation,
        gateway=LLMGateway(session, str(tenant.id), user_id=str(user.id)),
    )


# ---------- T3：DB 驱动与三级解析 ----------


async def test_registry_dto_live_duty_prompt_takes_effect(db_session):
    tenant, _, _ = await _make_context(db_session)
    await _seed_agent(
        db_session,
        tenant.id,
        key="campus_qa",
        duty_prompt="职责 A：只回答校园官方问题",
        intents=("CAMPUS_RAG", "GENERAL_CAMPUS"),
    )
    service = AgentRegistryService(db_session, str(tenant.id))

    dto = await service.get_dto_by_key("campus_qa")
    assert isinstance(dto, AgentRegistryDTO)
    assert dto.agent_key == "campus_qa"
    assert dto.duty_prompt == "职责 A：只回答校园官方问题"
    assert dto.tool_whitelist == ()
    assert dto.allowed_roles == ("STUDENT",)
    assert dto.model_type == "CHAT"
    assert dto.supported_intents == ("CAMPUS_RAG", "GENERAL_CAMPUS")
    assert dto.enabled is True
    assert dto.sort_order == 1
    assert dto.display_name == "campus_qa display"

    # 管理端改 DB 后单行实时读取立即生效（不读列表缓存）
    await db_session.execute(
        update(AgentRegistry)
        .where(AgentRegistry.tenant_id == tenant.id, AgentRegistry.agent_key == "campus_qa")
        .values(duty_prompt="职责 B：新版职责")
    )
    await db_session.commit()
    refreshed = await service.get_dto_by_key("campus_qa")
    assert refreshed.duty_prompt == "职责 B：新版职责"


async def test_resolve_skill_three_tier_and_unknown_none(db_session):
    # 第二级：4 个内置 agent_key（campus_qa 沿用 CampusRagSkill）
    for key, expected_skill_id in (
        ("campus_qa", "campus_rag"),
        ("academic", "academic"),
        ("campus_life", "campus_life"),
        ("service", "service"),
    ):
        skill = get_skill_for_agent(key)
        assert skill is not None, key
        assert skill.skill_id == expected_skill_id

    # 第三级：`_SKILL_BY_INTENT` 兜底（意图键大小写均可，hybrid 是意图键而非 agent_key）
    assert build_skill(None, agent_key="ACADEMIC") is not None
    assert build_skill(None, agent_key="hybrid") is not None
    assert build_skill(None, agent_key="HYBRID") is not None

    # 未命中返回 None，调用方不得抛异常
    assert build_skill(None, agent_key="no_such_agent") is None
    tenant = await _tenant(db_session)
    assert (
        await resolve_skill("no_such_agent", session=db_session, tenant_id=str(tenant.id))
        is None
    )
    # DB 无行时仍可解析内置键（第一级空 → 第二级）
    resolved = await resolve_skill(
        "campus_qa", session=db_session, tenant_id=str(tenant.id)
    )
    assert resolved is not None and resolved.skill_id == "campus_rag"


async def test_builtin_default_prompt_and_duty_prompt_override(db_session, mock_llm):
    for skill in (CampusRagSkill(), AcademicSkill(), CampusLifeSkill(), ServiceSkill()):
        assert skill.default_system_prompt

    tenant, user, conversation = await _make_context(db_session)
    ctx = SkillContext(
        session=db_session,
        tenant_id=str(tenant.id),
        user=user,
        conversation=conversation,
        content="选课规则是什么",
        intent=IntentDecision("ACADEMIC", "选课规则是什么"),
        history=[],
        gateway=LLMGateway(db_session, str(tenant.id), user_id=str(user.id)),
    )

    async for _ in AcademicSkill().handle(ctx):
        pass
    system_default = mock_llm["stream"][-1]["messages"][0]["content"]
    assert "你是云南财经大学 Academic Agent" in system_default

    # ctx.duty_prompt 非空 → 覆盖内置默认 prompt
    ctx_with_duty = replace(ctx)
    setattr(ctx_with_duty, "duty_prompt", "【DB 职责】只回答教务与奖学金政策")
    async for _ in AcademicSkill().handle(ctx_with_duty):
        pass
    system_override = mock_llm["stream"][-1]["messages"][0]["content"]
    assert "【DB 职责】只回答教务与奖学金政策" in system_override
    assert "你是云南财经大学 Academic Agent" not in system_override

    # build_skill 装配 DutyPromptSkill：解析时把 DB duty_prompt 注入 ctx（不改写全局单例）
    dto = AgentRegistryDTO(
        agent_key="academic",
        display_name="Academic Agent",
        supported_intents=("ACADEMIC",),
        sort_order=1,
        enabled=True,
        duty_prompt="【DB 职责】新版注入",
    )
    skill = build_skill(dto)
    assert isinstance(skill, DutyPromptSkill)
    fresh_ctx = replace(ctx)
    fresh_ctx.__dict__.pop("duty_prompt", None)
    async for _ in skill.handle(fresh_ctx):
        pass
    assert getattr(fresh_ctx, "duty_prompt") == "【DB 职责】新版注入"
    assert "【DB 职责】新版注入" in mock_llm["stream"][-1]["messages"][0]["content"]


# ---------- T4：上下文接力与超时配置 ----------


async def test_sequential_prior_outputs_injection_order(db_session, mock_llm):
    tenant, user, conversation = await _make_context(db_session)
    seen: list[tuple[str, dict]] = []

    class _Probe(BaseAgentSkill):
        def __init__(self, key: str) -> None:
            self.skill_id = key
            self.supported_intents = ("ACADEMIC",)

        async def handle(self, ctx: SkillContext):
            seen.append((self.skill_id, dict(ctx.prior_outputs)))
            yield StreamEvent("delta", {"content": f"answer-{self.skill_id}"})
            yield StreamEvent(
                "finished",
                {"model_name": "probe", "prompt_tokens": 1, "completion_tokens": 1},
            )

    plan = AgentPlan(
        agents=["academic", "service"],
        execution_mode="SEQUENTIAL",
        items=[("academic", _Probe("academic")), ("service", _Probe("service"))],
    )
    orchestrator = _new_orchestrator(db_session, tenant, user, conversation)
    events = [
        event
        async for event in orchestrator.execute(
            plan,
            intent=IntentDecision("SERVICE_GUIDE", "选课流程材料"),
            content="选课流程材料",
            history=[],
            guide_context=None,
            tool_results=None,
        )
    ]
    assert [event.event for event in events][-1] == "finished"

    assert seen == [
        ("academic", {}),
        ("service", {"academic": "answer-academic"}),
    ]


def test_timeout_constants_preserved_and_v11_override():
    assert orchestrator_module.TASK_TIMEOUT_SECONDS == 30
    assert orchestrator_module.AGENT_TIMEOUT_SECONDS == 20
    assert settings.V11_TASK_TIMEOUT_SECONDS == 45
    assert AgentOrchestrator._v11_task_timeout() == 45.0


async def test_subagent_gateway_passes_tools_and_tool_choice():
    class _Recorder:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def chat_completion(self, **kwargs):
            self.calls.append(kwargs)
            return "ok"

        async def chat_completion_stream(self, **kwargs):
            self.calls.append(kwargs)
            yield "chunk"

    recorder = _Recorder()
    wrapped = _SubagentGateway(recorder)

    assert await wrapped.chat_completion(messages=[], tools=_TOOLS, tool_choice="auto") == "ok"
    completion_call = recorder.calls[0]
    assert completion_call["tools"] == _TOOLS
    assert completion_call["tool_choice"] == "auto"
    assert completion_call["usage_type"] == "CHAT_SUBAGENT"

    stream = wrapped.chat_completion_stream(
        messages=[], tools=_TOOLS, tool_choice={"type": "function", "function": {"name": "kb_search"}}
    )
    assert [chunk async for chunk in stream] == ["chunk"]
    stream_call = recorder.calls[1]
    assert stream_call["tools"] == _TOOLS
    assert stream_call["tool_choice"]["function"]["name"] == "kb_search"
    assert stream_call["usage_type"] == "CHAT_SUBAGENT"
    assert stream_call["max_tokens"] == orchestrator_module._SUBAGENT_MAX_TOKENS


async def test_agent_run_log_message_id_backfilled(db_session, mock_llm):
    tenant, user, conversation = await _make_context(db_session)
    message = Message(conversation_id=conversation.id, role="user", content="选课规则")
    db_session.add(message)
    await db_session.commit()
    await db_session.refresh(message)
    conversation_id = conversation.id
    message_id = message.id

    orchestrator = _new_orchestrator(db_session, tenant, user, conversation)
    plan = AgentPlan(
        agents=["academic"],
        execution_mode="SINGLE",
        items=[("academic", get_skill_for_agent("academic"))],
    )
    intent = IntentDecision("ACADEMIC", "选课规则")
    async for _ in orchestrator.execute(
        plan,
        intent=intent,
        content="选课规则",
        history=[],
        guide_context=None,
        tool_results=None,
    ):
        pass

    await db_session.rollback()  # 结束当前事务快照，读取独立短事务写入的日志
    logs = (
        await db_session.execute(
            select(AgentRunLog).where(AgentRunLog.conversation_id == conversation_id)
        )
    ).scalars().all()
    assert len(logs) == 1
    assert logs[0].message_id == message_id
    assert logs[0].status == "SUCCESS"


# ---------- T5：tools / tool_calls ----------


async def _seed_chat_model(session, tenant) -> AiModelConfig:
    plain_key = "sk-v11-tools-secret"
    config = AiModelConfig(
        tenant_id=tenant.id,
        name="v11-tools-model",
        model_type="CHAT",
        provider="openai_compatible",
        base_url="http://127.0.0.1:9/v1",
        model_name="v11-tools-model",
        encrypted_api_key=encrypt_api_key(plain_key),
        api_key_preview=plain_key[:8],
        priority_role="PRIMARY",
    )
    session.add(config)
    await session.commit()
    await session.refresh(config)
    return config


async def test_tool_calls_parsed_from_non_stream_response(db_session, monkeypatch):
    tenant = await _tenant(db_session)
    await _seed_chat_model(db_session, tenant)
    gateway = LLMGateway(db_session, str(tenant.id))
    captured: dict = {}

    async def fake_request_chat(
        self, config, messages, temperature, max_tokens, *, tools=None, tool_choice=None
    ):
        captured.update(tools=tools, tool_choice=tool_choice)
        # `_request_chat` 是解析边界，返回的已是 `_parse_tool_calls` 规范化后的结构
        return (
            "正在检索",
            [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "kb_search", "arguments": '{"query":"学生证"}'},
                }
            ],
            {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
        )

    monkeypatch.setattr(LLMGateway, "_request_chat", fake_request_chat)
    result = await gateway.chat_completion(
        messages=[{"role": "user", "content": "补办学生证"}],
        tools=_TOOLS,
        tool_choice="auto",
    )

    assert captured["tools"] == _TOOLS
    assert captured["tool_choice"] == "auto"
    assert result.tool_calls == [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "kb_search", "arguments": '{"query":"学生证"}'},
        }
    ]


def test_parse_tool_calls_normalizes_and_returns_none():
    assert LLMGateway._parse_tool_calls({}) is None
    assert LLMGateway._parse_tool_calls({"tool_calls": []}) is None
    parsed = LLMGateway._parse_tool_calls(
        {
            "tool_calls": [
                {
                    "id": "c1",
                    "function": {"name": "calculate", "arguments": {"expression": "1+1"}},
                },
                {"id": "bad", "function": {}},
            ]
        }
    )
    assert parsed == [
        {
            "id": "c1",
            "type": "function",
            "function": {"name": "calculate", "arguments": '{"expression": "1+1"}'},
        }
    ]


async def test_tool_calls_accumulated_from_stream_fragments(db_session, monkeypatch):
    tenant = await _tenant(db_session)
    await _seed_chat_model(db_session, tenant)
    gateway = LLMGateway(db_session, str(tenant.id))

    frames = [
        (
            "",
            [
                {
                    "index": 0,
                    "id": "call_stream_1",
                    "type": "function",
                    "function": {"name": "kb_search", "arguments": ""},
                }
            ],
            None,
        ),
        ("", [{"index": 0, "function": {"arguments": '{"query":'}}], None),
        ("", [{"index": 0, "function": {"arguments": '"学生证"}'}}], None),
        ("", None, {"prompt_tokens": 9, "completion_tokens": 0, "total_tokens": 9}),
    ]

    async def fake_iter_stream_events(
        self, config, messages, temperature, max_tokens, tools=None, tool_choice=None
    ):
        assert tools == _TOOLS
        for frame in frames:
            yield frame

    monkeypatch.setattr(LLMGateway, "_iter_stream_events", fake_iter_stream_events)
    chunks = [
        chunk
        async for chunk in gateway.chat_completion_stream(
            messages=[{"role": "user", "content": "补办学生证"}],
            tools=_TOOLS,
            tool_choice="auto",
        )
    ]
    final = chunks[-1]
    assert final.finished is True
    assert final.result is not None
    assert final.result.tool_calls == [
        {
            "id": "call_stream_1",
            "type": "function",
            "function": {"name": "kb_search", "arguments": '{"query":"学生证"}'},
        }
    ]


async def test_stream_without_tool_calls_returns_none(db_session, monkeypatch):
    tenant = await _tenant(db_session)
    await _seed_chat_model(db_session, tenant)
    gateway = LLMGateway(db_session, str(tenant.id))

    async def fake_iter_stream_events(
        self, config, messages, temperature, max_tokens, tools=None, tool_choice=None
    ):
        yield ("普通回答", None, {"prompt_tokens": 2, "completion_tokens": 2, "total_tokens": 4})

    monkeypatch.setattr(LLMGateway, "_iter_stream_events", fake_iter_stream_events)
    chunks = [
        chunk
        async for chunk in gateway.chat_completion_stream(
            messages=[{"role": "user", "content": "你好"}],
            tools=_TOOLS,
        )
    ]
    final = chunks[-1]
    assert final.finished is True
    assert final.result.content == "普通回答"
    assert final.result.tool_calls is None