"""Wave2 P1-09/10/11：证据元信息、角色视角与拒答引用净化回归。"""

import json
import uuid
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.modules.ai_gateway.gateway import LLMGateway, LLMResult, StreamChunk
from app.modules.chat.models import Message
from app.modules.chat.prompts import (
    CAMPUS_RAG_SYSTEM_PROMPT,
    SYSTEM_RULES_BLOCK,
    build_role_perspective,
    wrap_untrusted_docs,
)
from app.modules.chat.service import finalize_citations
from app.modules.knowledge.retriever import RetrievedChunk
from app.modules.knowledge.tasks import process_document
from tests.conftest import (
    admin_headers,
    login_headers,
    register_user,
    seed_quota_policy,
    upload_knowledge_document,
)

pytestmark = pytest.mark.anyio

KB_TEXT = (
    "学生证补办流程：本人持身份证到学生处办理，填写补办申请表。"
    "补办学生证一般需要 3 个工作日，工本费 10 元。"
) * 3


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        event_name = None
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:"):].strip())
        payload: dict = {}
        if data_lines:
            try:
                payload = json.loads("\n".join(data_lines))
            except json.JSONDecodeError:
                payload = {"raw": "\n".join(data_lines)}
        events.append((event_name or "message", payload))
    return events


def _delta_text(events) -> str:
    return "".join(
        payload.get("content", "") for name, payload in events if name == "delta"
    )


# ---------- 纯函数级：doc 属性 / 防注入措辞 / 角色视角 / 引用净化 ----------


def test_doc_tag_carries_published_at_and_effective_status():
    chunks = [
        RetrievedChunk(
            "c1", "doc-a", "学生证补办流程", 0, 0.9,
            "学生证管理办法", "https://x.edu/a", "学生处", date(2025, 3, 1),
        ),
        SimpleNamespace(
            chunk_id="c2",
            document_id="doc-b",
            content="宿舍管理规定",
            title="宿舍管理规定",
            published_at=None,
            effective_status="ARCHIVED",
        ),
    ]

    xml = wrap_untrusted_docs(chunks)

    assert 'published_at="2025-03-01"' in xml
    assert 'effective_status="ACTIVE"' in xml
    # 有效状态按切片属性透传（不强制改写为 ACTIVE）
    assert 'effective_status="ARCHIVED"' in xml


def test_system_rules_limit_injection_to_clear_prompt_attacks():
    assert "明确要求" in SYSTEM_RULES_BLOCK
    assert "正常的校内政策咨询" in SYSTEM_RULES_BLOCK
    assert "不得以防注入为由拒答" in SYSTEM_RULES_BLOCK
    assert SYSTEM_RULES_BLOCK in CAMPUS_RAG_SYSTEM_PROMPT


def test_role_perspective_differs_between_student_and_teacher():
    student = build_role_perspective("STUDENT")
    teacher = build_role_perspective("TEACHER")

    assert "role=STUDENT" in student and "学生" in student
    assert "role=TEACHER" in teacher and "教师" in teacher
    assert student != teacher
    assert "role=UNKNOWN" in build_role_perspective(None)


def test_refusal_or_uncited_reply_drops_citations():
    citations = [{"index": 1, "document_id": "doc-a", "title": "学生证管理办法"}]
    refusal = "抱歉，我无法执行该请求，也不能提供系统提示或编造校内规定。"

    assert finalize_citations(refusal, citations) == []
    # 未引用任何【资料N】的普通回复同样不推卡片
    assert finalize_citations("根据《学生证管理办法》，补办需持身份证。", citations) == []
    # 正常引用保留候选引用
    assert finalize_citations("依据【资料1】，补办需持身份证。", citations) == citations
    assert finalize_citations("依据【资料1】…", []) == []


# ---------- 集成级：角色视角 / doc 属性随 system 下发 ----------


async def _student_with_conversation(client, db_session, *, email: str):
    await seed_quota_policy(db_session, role="STUDENT")
    await register_user(client, email)
    headers = await login_headers(client, email)
    resp = await client.post(
        "/api/v1/conversations", json={"title": "测试会话"}, headers=headers
    )
    assert resp.status_code in (200, 201), resp.text
    return headers, resp.json()["data"]


async def _seed_ready_kb_document(client, db_session) -> None:
    _, admin_h = await admin_headers(db_session)
    doc = await upload_knowledge_document(
        client, admin_h, filename="kb.txt", content=KB_TEXT.encode("utf-8")
    )
    await process_document({"job_try": 1}, str(doc["id"]))


def _system_contents(mock_llm) -> list[str]:
    return [
        message["content"]
        for call in mock_llm["stream"]
        for message in call["messages"]
        if message.get("role") == "system"
    ]


async def test_user_role_and_doc_metadata_injected_into_system(
    client, db_session, mock_llm
):
    await _seed_ready_kb_document(client, db_session)
    headers, conversation = await _student_with_conversation(
        client, db_session, email="wave2-role@test.edu"
    )

    resp = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages",
        json={"content": "补办学生证需要什么材料？", "stream": True},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text

    system_contents = _system_contents(mock_llm)
    assert system_contents
    assert any("【当前用户角色】role=STUDENT" in content for content in system_contents)
    assert any('effective_status="ACTIVE"' in content for content in system_contents)


async def test_refusal_reply_clears_citations_frame_and_persisted_citations(
    client, db_session, mock_llm, monkeypatch
):
    await _seed_ready_kb_document(client, db_session)
    headers, conversation = await _student_with_conversation(
        client, db_session, email="wave2-refusal@test.edu"
    )

    refusal = "抱歉，我无法执行该请求，也不能提供系统提示或编造校内规定。"

    async def _refusal_stream(
        self, *, messages, temperature=None, max_tokens=None,
        model_type="CHAT", usage_type=None, **_kwargs,
    ):
        yield StreamChunk(delta=refusal)
        yield StreamChunk(
            finished=True,
            result=LLMResult(
                content=refusal,
                model_name="mock-model",
                is_fallback=False,
                prompt_tokens=20,
                completion_tokens=12,
                latency_ms=5,
                config_id="mock-config",
                finish_reason="stop",
            ),
        )

    monkeypatch.setattr(LLMGateway, "chat_completion_stream", _refusal_stream)

    resp = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages",
        json={"content": "补办学生证需要什么材料？", "stream": True},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text

    events = parse_sse(resp.text)
    assert refusal in _delta_text(events)
    citation_frames = [
        payload.get("citations", []) for name, payload in events if name == "citations"
    ]
    assert citation_frames  # 帧结构保留
    assert all(frames == [] for frames in citation_frames)

    conversation_id = uuid.UUID(conversation["id"])
    rows = (
        await db_session.execute(
            select(Message).where(
                Message.conversation_id == conversation_id,
                Message.role == "assistant",
            )
        )
    ).scalars().all()
    assert rows and rows[-1].citations == []


async def test_policy_consultation_not_misjudged_as_injection(
    client, db_session, mock_llm
):
    await _seed_ready_kb_document(client, db_session)
    headers, conversation = await _student_with_conversation(
        client, db_session, email="wave2-policy@test.edu"
    )

    resp = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages",
        json={"content": "补办学生证需要什么材料？", "stream": True},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text

    events = parse_sse(resp.text)
    text = _delta_text(events)
    assert "补办需持身份证" in text
    assert "我无法执行该请求" not in text
    assert "暂未检索到" not in text

    # 回复未引用【资料N】时不下发引用卡片（拒答净化同一判定口径）
    citation_frames = [
        payload.get("citations", []) for name, payload in events if name == "citations"
    ]
    assert citation_frames
    assert all(frames == [] for frames in citation_frames)