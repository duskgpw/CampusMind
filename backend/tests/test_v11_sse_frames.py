"""V1.1 SSE 可选帧测试（C-SSE-FRAMES@1 / REQ-SSE-01~03）。

以伪 pipeline 驱动 ``stream_chat_message``：
- 现有 5 帧（meta/citations/delta/done/error）结构与顺序不变；
- ``tool_call`` / ``confirmation_required`` 为可选帧，仅透传，不进入 ``parts``/``citations``；
- ``meta.route_source`` 为可选字段（有则出现、无则缺省）；
- 异常路径只以 ``error`` 帧结束，不写 ``done``。
"""

import json

import pytest

import app.modules.chat.service as chat_service
from app.common.exceptions import AppError
from app.modules.chat.skills.base import StreamEvent

pytestmark = pytest.mark.anyio

FIVE_FRAME_EVENTS = frozenset({"meta", "citations", "delta", "done"})


def _parse(frame: str) -> tuple[str, dict]:
    assert frame.startswith("event: ") and "\ndata: " in frame
    event = frame.split("event: ", 1)[1].split("\n", 1)[0]
    data = json.loads(frame.split("data: ", 1)[1].strip())
    return event, data


def _dummy_args():
    conversation = type("Conv", (), {"id": None, "title": "t", "message_count": 0})()
    payload = type("Payload", (), {"content": "我的课表", "guide_context_id": None})()
    return {
        "session": None,
        "redis": None,
        "tenant": type("Tenant", (), {"id": None})(),
        "user": type("User", (), {"id": None})(),
        "conversation": conversation,
        "payload": payload,
    }


def _install_pipeline(monkeypatch, events: list[StreamEvent], *, explode: Exception | None = None):
    captured: dict = {}

    async def _fake_pipeline(*, state, **_kwargs):
        captured["state"] = state
        for event in events:
            yield event
        if explode is not None:
            raise explode

    monkeypatch.setattr(chat_service, "_run_chat_pipeline", _fake_pipeline)
    return captured


async def _collect(monkeypatch, events, *, explode=None) -> tuple[list[str], dict, list[dict]]:
    captured = _install_pipeline(monkeypatch, events, explode=explode)
    frames = [frame async for frame in chat_service.stream_chat_message(**_dummy_args())]
    parsed = [_parse(frame) for frame in frames]
    return [event for event, _data in parsed], captured.get("state", {}), [
        data for _event, data in parsed
    ]


async def test_optional_frames_keep_five_frame_order_and_skip_parts(monkeypatch):
    events = [
        StreamEvent("meta", {"user_message_id": "m1", "intent_type": "ACADEMIC", "agents": []}),
        StreamEvent("citations", {"citations": []}),
        StreamEvent("delta", {"content": "A"}),
        StreamEvent(
            "tool_call",
            {"phase": "start", "tool_name": "get_student_schedule", "ok": None, "summary": ""},
        ),
        StreamEvent("delta", {"content": "B"}),
        StreamEvent(
            "tool_call",
            {"phase": "end", "tool_name": "get_student_schedule", "ok": True, "summary": "ok"},
        ),
        StreamEvent(
            "confirmation_required",
            {
                "task_id": "t1",
                "action_type": "publish_class_notice",
                "nonce": "n1",
                "title": "确认发布通知",
                "preview": "收件人 2 人",
            },
        ),
        StreamEvent("done", {"assistant_message_id": "a1", "conversation_title": "t"}),
    ]
    names, state, data = await _collect(monkeypatch, events)

    assert names == [
        "meta",
        "citations",
        "delta",
        "tool_call",
        "delta",
        "tool_call",
        "confirmation_required",
        "done",
    ]
    # 5 帧子序列顺序不变：meta 先、citations 次、done 尾
    assert names[0] == "meta"
    assert names[1] == "citations"
    assert names[-1] == "done"
    assert set(names) >= FIVE_FRAME_EVENTS
    # 可选帧只透传：不进入 parts/citations（parts 只含 delta 文本）
    assert state["parts"] == ["A", "B"]
    assert state["citations"] == []
    assert state["persisted"] is False
    # 两帧结构字段原样透出
    tool_data = data[3]
    assert tool_data["tool_name"] == "get_student_schedule"
    confirm_data = data[6]
    assert confirm_data["nonce"] == "n1"
    assert confirm_data["action_type"] == "publish_class_notice"


async def test_meta_route_source_is_optional(monkeypatch):
    with_source = [
        StreamEvent("meta", {"intent_type": "ACADEMIC", "route_source": "rule"}),
        StreamEvent("delta", {"content": "x"}),
        StreamEvent("done", {}),
    ]
    names, _state, data = await _collect(monkeypatch, with_source)
    assert names[0] == "meta"
    assert data[0]["route_source"] == "rule"

    without_source = [
        StreamEvent("meta", {"intent_type": "GENERAL"}),
        StreamEvent("done", {}),
    ]
    names, _state, data = await _collect(monkeypatch, without_source)
    assert names[0] == "meta"
    assert "route_source" not in data[0]
    # 5 帧结构不因 route_source 扩展而改变
    assert "route_source" not in chat_service._format_sse("meta", {"intent_type": "GENERAL"})


async def test_exception_path_emits_only_error_without_done(monkeypatch):
    class _UpstreamError(AppError):
        code = "AI_PROVIDER_UNAVAILABLE"
        http_status = 503

    events = [
        StreamEvent("meta", {"intent_type": "GENERAL"}),
        StreamEvent("delta", {"content": "部分回答"}),
    ]
    names, state, data = await _collect(
        monkeypatch, events, explode=_UpstreamError("上游不可用")
    )

    assert names == ["meta", "delta", "error"]
    assert "done" not in names
    assert data[-1]["code"] == "AI_PROVIDER_UNAVAILABLE"
    # 错误路径不持久化未完成的部分回答（无异常中断的兜底持久化在此不触发）
    assert state["persisted"] is False

async def test_pipeline_forwards_tool_and_confirmation_frames(monkeypatch):
    """直走 `_run_chat_pipeline`（不 mock 该函数）：orchestrator 产出的两帧必须穿透到 SSE。"""
    from unittest.mock import AsyncMock, MagicMock

    from app.modules.chat.intent_router import IntentDecision

    events = [
        StreamEvent("delta", {"content": "A"}),
        StreamEvent(
            "tool_call",
            {"phase": "start", "tool_name": "get_student_schedule", "ok": None, "summary": ""},
        ),
        StreamEvent(
            "confirmation_required",
            {
                "task_id": "t1",
                "action_type": "publish_class_notice",
                "nonce": "n1",
                "title": "确认发布通知",
                "preview": "收件人 2 人",
            },
        ),
        StreamEvent("citations", {"citations": []}),
        StreamEvent("finished", {"model_name": "mock", "finish_reason": "stop"}),
    ]

    class _FakeOrchestrator:
        def __init__(self, **_kwargs):
            self.last_agents_involved = ["personal_assistant"]

        async def resolve_plan(self, intent, content):
            return type(
                "Plan", (), {"agents": ["personal_assistant"], "execution_mode": "SINGLE", "items": []}
            )()

        async def execute_v11(self, plan, **_kwargs):
            for event in events:
                yield event

    async def _guide(*_args, **_kwargs):
        return None

    async def _history(*_args, **_kwargs):
        return []

    async def _route(**_kwargs):
        return IntentDecision(
            "GENERAL", "我的任务", agents=["personal_assistant"], route_source="rule"
        )

    class _FakeQuota:
        def __init__(self, *_args, **_kwargs):
            pass

        async def remaining_today(self, *, user):
            return 100

    monkeypatch.setattr(chat_service, "QuotaService", _FakeQuota)
    monkeypatch.setattr(chat_service, "AgentOrchestrator", _FakeOrchestrator)
    monkeypatch.setattr(chat_service, "LLMGateway", lambda *_a, **_k: object())
    monkeypatch.setattr(chat_service, "_load_guide_context", _guide)
    monkeypatch.setattr(chat_service, "load_recent_messages", _history)
    monkeypatch.setattr(chat_service, "route_intent", _route)

    session = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    conversation = type(
        "Conv", (), {"id": None, "message_count": 0, "last_message_at": None, "title": "t"}
    )()
    payload = type("Payload", (), {"content": "我的任务", "guide_context_id": None})()
    state: dict = {}

    produced = [
        event
        async for event in chat_service._run_chat_pipeline(
            session=session,
            redis=None,
            tenant=type("Tenant", (), {"id": None})(),
            user=type("User", (), {"id": None, "role": "STUDENT"})(),
            conversation=conversation,
            payload=payload,
            state=state,
        )
    ]
    names = [event.event for event in produced]

    assert "tool_call" in names
    assert "confirmation_required" in names
    assert names.index("meta") < names.index("tool_call") < names.index("confirmation_required")
    # 两帧只穿透、不进入持久化正文（parts/citations 由外层 stream_chat_message 汇总）
    assert state["persisted"] is True
    assert produced[names.index("confirmation_required")].data["nonce"] == "n1"