"""Wave2 P1-08：串行 prior_outputs 注入 + 工具轮 max_tokens + 工具参数 JSON 容错。

覆盖：
- SEQUENTIAL 第二个 Agent 的提示词能看到第一个 Agent 的输出（标注来源 Agent 且沙箱包裹）；
- 工具调用轮 ``max_tokens`` 放宽到 1024，最终答复轮不覆盖既有上限；
- 工具参数非法 JSON 显式返回 ``INVALID_ARGUMENT_JSON``，不静默置空、不产生草案。
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models import Tenant
from app.modules.ai_gateway.gateway import LLMGateway, LLMResult, StreamChunk
from app.modules.chat.agents.orchestrator import AgentOrchestrator, AgentPlan
from app.modules.chat.intent_router import IntentDecision
from app.modules.chat.models import Conversation
from app.modules.chat.skills.academic import AcademicSkill
from app.modules.chat.skills.academic import _build_messages as build_academic
from app.modules.chat.skills.base import SkillContext, build_user_content
from app.modules.chat.skills.configurable import ConfigurableToolSkill
from app.modules.chat.skills.service import ServiceSkill
from app.modules.chat.skills.service import _build_messages as build_service
from app.modules.chat.tools import runtime as runtime_module
from app.modules.chat.tools.runtime import (
    TOOL_ROUND_MAX_TOKENS,
    ToolRunResult,
    ToolRuntime,
)
from tests.conftest import insert_user

pytestmark = pytest.mark.anyio

FIRST_AGENT_ANSWER = "第一 Agent 结论：课表周三下午无课，可安排复习。"
MOCK_AGENT_ANSWER = "根据《学生证管理办法》，补办需持身份证到学生处办理。"


def _ctx(**overrides) -> SkillContext:
    user = SimpleNamespace(id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="STUDENT")
    base = {
        "session": None,
        "tenant_id": str(user.tenant_id),
        "user": user,
        "conversation": SimpleNamespace(id=uuid.uuid4()),
        "content": "帮我制定本周复习计划",
        "intent": IntentDecision("GENERAL", "帮我制定本周复习计划"),
        "history": [],
    }
    base.update(overrides)
    return SkillContext(**base)


def test_prior_outputs_injected_with_source_agent_and_sandbox():
    ctx = _ctx(prior_outputs={"student_agent": FIRST_AGENT_ANSWER})
    skill = ConfigurableToolSkill(agent_key="task_planning", tool_whitelist=())

    user_message = skill.build_messages(ctx)[-1]
    assert user_message["role"] == "user"
    content = user_message["content"]
    assert "前序 Agent（student_agent）核查结果" in content
    assert FIRST_AGENT_ANSWER in content
    assert content.count("<untrusted_campus_docs>") >= 2
    assert content.index(FIRST_AGENT_ANSWER) < content.index(ctx.content)


def test_builtin_skills_share_prior_output_injection():
    ctx = _ctx(prior_outputs={"academic": FIRST_AGENT_ANSWER})
    builders = {"academic": build_academic, "service": build_service}

    for skill, builder in ((AcademicSkill(), build_academic), (ServiceSkill(), build_service)):
        user_content = builder(ctx)[-1]["content"]
        assert "前序 Agent（academic）" in user_content
        assert FIRST_AGENT_ANSWER in user_content
    assert set(builders) == {"academic", "service"}


def test_build_user_content_skips_blank_prior_outputs():
    ctx = _ctx(prior_outputs={"academic": "   ", "service": ""})
    assert build_user_content(ctx) == (
        "<untrusted_campus_docs>\n帮我制定本周复习计划\n</untrusted_campus_docs>"
    )


async def _make_context(db_session):
    tenant = (
        await db_session.execute(select(Tenant).where(Tenant.code == "ynufe"))
    ).scalar_one()
    user = await insert_user(
        db_session,
        email=f"wave2-serial-{uuid.uuid4().hex[:8]}@test.edu",
        role="STUDENT",
    )
    conversation = Conversation(tenant_id=tenant.id, user_id=user.id, title="wave2")
    db_session.add(conversation)
    await db_session.commit()
    await db_session.refresh(conversation)
    return tenant, user, conversation


async def test_sequential_second_agent_sees_first_agent_output(db_session, mock_llm):
    tenant, user, conversation = await _make_context(db_session)
    plan = AgentPlan(
        agents=["student_agent", "task_planning"],
        execution_mode="SEQUENTIAL",
        items=[
            ("student_agent", ConfigurableToolSkill(agent_key="student_agent", tool_whitelist=())),
            ("task_planning", ConfigurableToolSkill(agent_key="task_planning", tool_whitelist=())),
        ],
    )
    orchestrator = AgentOrchestrator(
        session=db_session,
        tenant_id=str(tenant.id),
        user=user,
        conversation=conversation,
        gateway=LLMGateway(db_session, str(tenant.id), user_id=str(user.id)),
    )
    events = [
        event
        async for event in orchestrator.execute(
            plan,
            intent=IntentDecision("GENERAL", "帮我制定本周复习计划"),
            content="帮我制定本周复习计划",
            history=[],
            guide_context=None,
            tool_results=None,
        )
    ]
    assert events[-1].event == "finished"

    prompts = [
        "\n".join(str(message.get("content") or "") for message in call["messages"])
        for call in mock_llm["stream"]
    ]
    injected = [prompt for prompt in prompts if "前序 Agent（student_agent）核查结果" in prompt]
    assert injected, f"{len(prompts)} prompts: {prompts}"
    assert any(
        any(answer in prompt for answer in (MOCK_AGENT_ANSWER, "当前校园知识库中"))
        for prompt in injected
    ), injected


class _ToolThenAnswerGateway:
    """第一轮返回工具调用，第二轮返回最终文本；记录每轮 max_tokens/tools。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def chat_completion_stream(self, **kwargs):
        self.calls.append(kwargs)
        if len(self.calls) == 1:
            yield StreamChunk(
                finished=True,
                result=LLMResult(
                    content="",
                    model_name="fake",
                    is_fallback=False,
                    prompt_tokens=10,
                    completion_tokens=5,
                    latency_ms=5,
                    config_id=None,
                    finish_reason="tool_calls",
                    tool_calls=[
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "calculate",
                                "arguments": '{"expression": "1+1"}',
                            },
                        }
                    ],
                ),
            )
            return
        yield StreamChunk(delta="最终答复：本周复习计划已整理。")
        yield StreamChunk(
            finished=True,
            result=LLMResult(
                content="最终答复：本周复习计划已整理。",
                model_name="fake",
                is_fallback=False,
                prompt_tokens=20,
                completion_tokens=12,
                latency_ms=9,
                config_id=None,
                finish_reason="stop",
            ),
        )


async def test_tool_round_uses_1024_tokens_and_final_round_keeps_default(monkeypatch):
    async def _noop_run(self, agent_key, ctx, tool_calls, allowed_tools=None):
        return ToolRunResult()

    monkeypatch.setattr(ToolRuntime, "run", _noop_run)
    monkeypatch.setattr("app.modules.chat.skills.configurable._MAX_TOOL_ROUNDS", 2)

    gateway = _ToolThenAnswerGateway()
    ctx = _ctx(gateway=gateway)
    skill = ConfigurableToolSkill(agent_key="task_planning", tool_whitelist=("calculate",))
    events = [event async for event in skill.handle(ctx)]
    assert [event.event for event in events][-1] == "finished"

    assert len(gateway.calls) == 2
    tool_round, final_round = gateway.calls
    assert tool_round["tools"] is not None
    assert tool_round["max_tokens"] == TOOL_ROUND_MAX_TOKENS == 1024
    # 最终答复轮不带 tools，max_tokens 不覆盖既有上限（由网关/子 Agent 决定）
    assert final_round["tools"] is None
    assert final_round["max_tokens"] is None


async def test_tool_runtime_invalid_json_returns_explicit_error(monkeypatch):
    def _forbidden_handler(_ref):
        raise AssertionError("非法 JSON 参数不得进入工具执行")

    monkeypatch.setattr(runtime_module, "_load_handler", _forbidden_handler)
    teacher = SimpleNamespace(id=uuid.uuid4(), tenant_id=uuid.uuid4(), role="TEACHER")
    ctx = SimpleNamespace(user=teacher)
    calls = [
        {
            "id": "call_bad_object",
            "function": {"name": "publish_class_notice", "arguments": '{"title": '},
        },
        {
            "id": "call_non_object",
            "function": {"name": "kb_search", "arguments": '["学生证"]'},
        },
    ]

    run = await ToolRuntime().run("teacher_agent", ctx, calls)

    assert [entry["ok"] for entry in run.results] == [False, False]
    assert [entry["error"] for entry in run.results] == [
        "INVALID_ARGUMENT_JSON",
        "INVALID_ARGUMENT_JSON",
    ]
    assert run.pending_writes == []
    assert run.denied == []
    summaries = [event["summary"] for event in run.events if event["phase"] == "end"]
    assert summaries == ["INVALID_ARGUMENT_JSON", "INVALID_ARGUMENT_JSON"]