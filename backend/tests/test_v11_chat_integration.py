"""V1.1 阶段5收口：对话主链路与个人模块融合回归测试。

覆盖三项端到端融合修复：
1. 联合检索（KnowledgeRetriever + PersonalRetriever）与 Citation.scope 透传；
2. ConfigurableToolSkill 多轮工具闭环（读后写不丢第 1 轮 tool_calls）+ prior_outputs 注入 + 写/学习计划路由；
3. 已授权个人偏好与已确认记忆注入（未确认记忆/停用偏好严格隔离）。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.models import PersonalDocument, PersonalKnowledgeChunk, Tenant
from app.modules.ai_gateway.gateway import LLMResult
from app.modules.chat.agent_models import AgentRegistry
from app.modules.chat.agents.orchestrator import AgentOrchestrator
from app.modules.chat.agents.registry import AgentRegistryService
from app.modules.chat.intent_router import route_intent
from app.modules.chat.models import Conversation
from app.modules.chat.prompts import wrap_untrusted_docs
from app.modules.chat.skills.base import SkillContext, build_citations
from app.modules.chat.skills.configurable import ConfigurableToolSkill
from app.modules.knowledge.retriever import RetrievedChunk
from app.modules.personal.models import PersonalMemory, PersonalPreference
from app.modules.personal.retriever import UnifiedChunk
from tests.conftest import register_user

pytestmark = pytest.mark.anyio


def test_build_citations_and_prompt_carry_scope_only_when_present():
    legacy = [
        RetrievedChunk("c1", "d1", "公共内容", 0, 0.88, "手册", "https://x.edu", "学校", None)
    ]
    legacy_cits = build_citations(legacy)
    assert "scope" not in legacy_cits[0]
    assert "scope=" not in wrap_untrusted_docs(legacy)

    unified = [
        UnifiedChunk("c1", "d1", "官方奖学金条件", 0, 0.9, "PUBLIC", "学生手册", "https://x.edu", "学校"),
        UnifiedChunk("c2", "d2", "我的比赛获奖经历", 0, 0.72, "PERSONAL", "奖学金自述草稿.md"),
    ]
    unified_cits = build_citations(unified)
    assert [c["scope"] for c in unified_cits] == ["PUBLIC", "PERSONAL"]
    xml = wrap_untrusted_docs(unified)
    assert 'scope="公共知识库"' in xml
    assert 'scope="我的知识库"' in xml


async def test_intent_routing_for_write_study_plan_notice_and_personal_kb():
    class _NoLLM:
        async def chat_completion(self, **_kwargs):
            raise AssertionError("确定性场景不应调用 LLM 意图分类")

    gw = _NoLLM()

    d_s06 = await route_intent(
        gateway=gw, history=[], content="帮我制定未来 3 天复习计划并写入日程（避开我的课表）"
    )
    assert d_s06.agents == ["student_agent", "task_planning", "business_execution"]
    assert d_s06.execution_mode == "SEQUENTIAL"

    d_t07_s2 = await route_intent(
        gateway=gw, history=[], content="帮我制定未来 7 天复习计划，并避开我的课表"
    )
    assert d_t07_s2.agents == ["student_agent", "task_planning"]

    d_notice = await route_intent(
        gateway=gw, history=[], content="帮我给计算机科学与技术2024级1班发布一条周三晚停课通知"
    )
    assert d_notice.agents == ["business_execution"]
    assert d_notice.route_source == "rule"

    d_sim_notice = await route_intent(
        gateway=gw, history=[], content="帮我看看班级通知里有什么"
    )
    assert d_sim_notice.agents == ["teacher_agent"]

    d_kb = await route_intent(
        gateway=gw, history=[], content="请帮我检索我上传的个人知识库文档"
    )
    assert d_kb.intent_type == "HYBRID"
    assert d_kb.agents == ["knowledge_agent"]


async def test_configurable_multi_round_tool_loop_and_context_injection(
    client, db_session, monkeypatch
):
    await register_user(client, "multi-teacher@test.edu")
    from app.models import User

    user = (
        await db_session.execute(select(User).where(User.email == "multi-teacher@test.edu"))
    ).scalar_one()
    user.role = "TEACHER"
    # P1-07（Batch1B）注册自动建 STUDENT 档案；写工具角色口径以 profile_type 优先，
    # 故真实教师场景需同步档案类型，否则 publish_class_notice 会被判 TOOL_PERMISSION_DENIED
    from app.modules.personal.models import PersonalProfile

    profile = (
        await db_session.execute(
            select(PersonalProfile).where(PersonalProfile.user_id == user.id)
        )
    ).scalar_one()
    profile.profile_type = "TEACHER"
    await db_session.commit()
    await db_session.refresh(user)
    conv = Conversation(tenant_id=user.tenant_id, user_id=user.id, title="多轮工具")
    db_session.add(conv)
    await db_session.commit()
    await db_session.refresh(conv)

    from app.modules.campus_sim.models import SimClass

    sim_class = SimClass(
        tenant_id=user.tenant_id,
        class_code="TEST-CS-01",
        class_name="测试计科1班",
        grade="2024",
        major="计科",
        head_teacher_id=user.id,
        student_count=2,
        is_mock_data=True,
    )
    db_session.add(sim_class)
    await db_session.commit()
    await db_session.refresh(sim_class)

    # Mock LLM：第 0 轮调 get_class_information，第 1 轮调 publish_class_notice，第 2 轮收口总结
    calls: list[dict] = []

    class _StreamChunk:
        def __init__(self, *, delta: str = "", result: LLMResult | None = None):
            self.delta = delta
            self.finished = result is not None
            self.result = result

    class _FakeGateway:
        async def chat_completion_stream(self, **kwargs):
            calls.append(kwargs)
            idx = len(calls)
            if idx == 1:
                yield _StreamChunk(
                    result=LLMResult(
                        content="",
                        model_name="fake",
                        is_fallback=False,
                        prompt_tokens=10,
                        completion_tokens=10,
                        latency_ms=10,
                        config_id=None,
                        finish_reason="tool_calls",
                        tool_calls=[
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "get_class_information",
                                    "arguments": "{}",
                                },
                            }
                        ],
                    )
                )
            elif idx == 2:
                assert kwargs.get("tools") is not None
                yield _StreamChunk(
                    result=LLMResult(
                        content="",
                        model_name="fake",
                        is_fallback=False,
                        prompt_tokens=10,
                        completion_tokens=10,
                        latency_ms=10,
                        config_id=None,
                        finish_reason="tool_calls",
                        tool_calls=[
                            {
                                "id": "call_2",
                                "type": "function",
                                "function": {
                                    "name": "publish_class_notice",
                                    "arguments": (
                                        f'{{"notice_type":"CLASS_NOTICE","target_class_id":"{sim_class.id}",'
                                        '"title":"停课通知","notice_content":"本周三停课一次"}'
                                    ),
                                },
                            }
                        ],
                    )
                )
            else:
                # 已有 pending_writes 后末轮不再传入 tools，强制模型总结草案
                assert kwargs.get("tools") is None
                yield _StreamChunk(delta="已为您生成班级通知草案，请点击确认发布。")
                yield _StreamChunk(
                    result=LLMResult(
                        content="已为您生成班级通知草案，请点击确认发布。",
                        model_name="fake",
                        is_fallback=False,
                        prompt_tokens=10,
                        completion_tokens=15,
                        latency_ms=10,
                        config_id=None,
                        finish_reason="stop",
                    )
                )

    skill = ConfigurableToolSkill(
        agent_key="business_execution",
        tool_whitelist=("get_class_information", "publish_class_notice"),
    )
    from app.modules.chat.intent_router import IntentDecision

    ctx = SkillContext(
        session=db_session,
        tenant_id=str(user.tenant_id),
        user=user,
        conversation=conv,
        content="帮我给测试计科1班发布一条周三停课通知",
        intent=IntentDecision("GENERAL", "通知", agents=["business_execution"]),
        history=[],
        gateway=_FakeGateway(),
        prior_outputs={"student_agent": "课表无冲突时间"},
        authorized_context="- [偏好 STUDY/daily_review] 每日复习2小时",
    )

    events = [event async for event in skill.handle(ctx)]
    names = [e.event for e in events]
    assert "confirmation_required" in names
    assert "delta" in names
    confirm = next(e for e in events if e.event == "confirmation_required").data
    assert confirm["action_type"] == "publish_class_notice"
    assert len(calls) == 3

    first_prompt = "\n".join(m["content"] for m in calls[0]["messages"] if isinstance(m.get("content"), str))
    assert "课表无冲突时间" in first_prompt
    assert "每日复习2小时" in first_prompt


async def test_orchestrator_authorized_context_and_personal_kb_isolation(
    client, db_session
):
    await register_user(client, "orch-kb-owner@test.edu")
    await register_user(client, "orch-kb-other@test.edu")
    from app.models import User

    owner = (
        await db_session.execute(select(User).where(User.email == "orch-kb-owner@test.edu"))
    ).scalar_one()
    other = (
        await db_session.execute(select(User).where(User.email == "orch-kb-other@test.edu"))
    ).scalar_one()

    # 写入偏好与记忆（激活偏好 + 已确认记忆 + 未确认记忆 + 停用偏好）
    db_session.add_all(
        [
            PersonalPreference(
                tenant_id=owner.tenant_id,
                user_id=owner.id,
                pref_category="STUDY",
                pref_key="active_rule",
                pref_value="每日复习2小时，避开22点后",
                is_active=True,
            ),
            PersonalPreference(
                tenant_id=owner.tenant_id,
                user_id=owner.id,
                pref_category="STUDY",
                pref_key="disabled_rule",
                pref_value="应被过滤的停用偏好",
                is_active=False,
            ),
            PersonalMemory(
                tenant_id=owner.tenant_id,
                user_id=owner.id,
                memory_type="FACT",
                memory_source="USER_EXPLICIT",
                content="目标申请国家奖学金",
                is_confirmed=True,
            ),
            PersonalMemory(
                tenant_id=owner.tenant_id,
                user_id=owner.id,
                memory_type="PREFERENCE",
                memory_source="AI_INFERRED",
                content="未确认的AI推断记忆绝不能注入",
                is_confirmed=False,
            ),
        ]
    )

    doc = PersonalDocument(
        tenant_id=owner.tenant_id,
        owner_id=owner.id,
        document_name="奖学金个人自述草稿.md",
        file_name="scholarship_draft.md",
        file_ext="md",
        file_size_bytes=120,
        file_hash_sha256="a" * 64,
        storage_path=f"personal/{owner.id}/draft.md",
        processing_status="ready",
    )
    db_session.add(doc)
    await db_session.flush()
    vec = [1.0] + [0.0] * 1023
    db_session.add(
        PersonalKnowledgeChunk(
            tenant_id=owner.tenant_id,
            owner_id=owner.id,
            document_id=doc.id,
            chunk_index=0,
            content="本人已完成国家级大创项目并获校级三好学生，待补成绩单盖章件。",
            embedding=vec,
        )
    )
    conv = Conversation(tenant_id=owner.tenant_id, user_id=owner.id, title="联合检索")
    db_session.add(conv)
    await db_session.commit()

    class _VecGateway:
        async def create_embeddings(self, _texts):
            return [vec]

    from app.modules.chat.intent_router import IntentDecision
    from app.modules.chat.skills.knowledge_agent import KnowledgeAgentSkill

    orch_owner = AgentOrchestrator(
        session=db_session,
        tenant_id=str(owner.tenant_id),
        user=owner,
        conversation=conv,
        gateway=_VecGateway(),
    )
    auth_text = await orch_owner._load_authorized_personal_context()
    assert auth_text is not None
    assert "每日复习2小时，避开22点后" in auth_text
    assert "目标申请国家奖学金" in auth_text
    assert "应被过滤的停用偏好" not in auth_text
    assert "未确认的AI推断记忆绝不能注入" not in auth_text

    chunks = await orch_owner._retrieve(
        IntentDecision("HYBRID", "奖学金自述草稿", agents=["knowledge_agent"]),
        "奖学金自述草稿",
        KnowledgeAgentSkill(),
        session=db_session,
        gateway=_VecGateway(),
    )
    assert any(
        getattr(c, "scope", None) == "PERSONAL" and c.document_id == str(doc.id)
        for c in chunks
    )

    orch_other = AgentOrchestrator(
        session=db_session,
        tenant_id=str(other.tenant_id),
        user=other,
        conversation=conv,
        gateway=_VecGateway(),
    )
    other_chunks = await orch_other._retrieve(
        IntentDecision("HYBRID", "奖学金自述草稿", agents=["knowledge_agent"]),
        "奖学金自述草稿",
        KnowledgeAgentSkill(),
        session=db_session,
        gateway=_VecGateway(),
    )
    assert not any(c.document_id == str(doc.id) for c in other_chunks)
