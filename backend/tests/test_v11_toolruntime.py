"""V1.1 ToolRuntime 契约测试（C-TOOL-LOOP@1 / REQ-TR-01~04）。

覆盖：
- REQ-TR-01：身份只取 ``ctx.user``；LLM 入参携带的 ``user_id``/``tenant_id`` 被丢弃。
- REQ-TR-02：白名单外 / 角色不符 → ``ok=false`` + ``TOOL_PERMISSION_DENIED`` + DENIED 审计。
- REQ-TR-03：多个 READ 以独立 session 并行执行（总耗时显著小于串行）。
- REQ-TR-04：单轮 >3 次调用以 ``MAX_TOOL_CALLS`` 截断并置 ``truncated=True``。
- WRITE：不落任何业务表，只返回 ``pending_writes`` 草案。
"""

import asyncio
import time
import uuid

import pytest
from sqlalchemy import func, select

from app.models import AgentExecutionRecord, PersonalProfile, PersonalTask
from app.modules.chat.tools.registry import TOOL_REGISTRY, ToolDefinition
from app.modules.chat.tools.runtime import MAX_TOOL_CALLS, ToolRuntime
from tests.conftest import insert_user

pytestmark = pytest.mark.anyio

SLOW_TOOL = "t10_slow_read"
SLOW_TOOL_SECONDS = 0.2
_PARALLEL_TRACE: dict[str, list] = {"sessions": [], "starts": [], "ends": []}


async def _slow_read(ctx, args, session):
    """测试专用 READ：记录 session 与起止时间，用于并行/独立会话断言。"""
    _PARALLEL_TRACE["sessions"].append(id(session))
    _PARALLEL_TRACE["starts"].append(time.perf_counter())
    await asyncio.sleep(SLOW_TOOL_SECONDS)
    _PARALLEL_TRACE["ends"].append(time.perf_counter())
    return {"ok": True, "session_id": id(session)}


def _ctx(user, *, role: str = "STUDENT"):
    return type(
        "Ctx",
        (),
        {"user": type("U", (), {"id": user.id, "tenant_id": user.tenant_id, "role": role})()},
    )()


def _register_slow_tool() -> None:
    TOOL_REGISTRY.register(
        ToolDefinition(
            name=SLOW_TOOL,
            description="test-only slow read tool",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            kind="read",
            allowed_roles=("STUDENT",),
            requires_confirmation=False,
            action_type=None,
            parallel_safe=True,
            handler_ref=f"{__name__}._slow_read",
        )
    )


def _unregister_slow_tool() -> None:
    # ToolRegistry 仅有 reset()，测试内按名移除以免污染其它用例
    TOOL_REGISTRY._definitions.pop(SLOW_TOOL, None)


async def _seed_student(db_session) -> object:
    user = await insert_user(
        db_session, email=f"v11-tools-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )
    db_session.add(
        PersonalProfile(
            tenant_id=user.tenant_id,
            user_id=user.id,
            profile_type="STUDENT",
            full_name="工具测试学生",
            student_or_staff_no="20260001",
            dorm_building="1 栋",
            dorm_room="101",
        )
    )
    await db_session.commit()
    return user


async def test_identity_args_are_dropped_and_write_only_returns_pending(db_session):
    user = await _seed_student(db_session)
    forged_user = uuid.uuid4()
    forged_tenant = uuid.uuid4()
    runtime = ToolRuntime()
    ctx = _ctx(user)

    read_result = await runtime.run(
        "student_agent",
        ctx,
        [
            {
                "id": "call_read",
                "name": "get_student_profile",
                "arguments": {"user_id": str(forged_user), "tenant_id": str(forged_tenant)},
            }
        ],
    )
    assert read_result.results[0]["ok"] is True, read_result.results[0]
    profile = read_result.results[0]["result"]["profile"]
    # 读到的是 ctx.user 的档案（伪造身份未生效，否则会 NOT_FOUND）
    assert profile["student_or_staff_no"] == "20260001"
    assert forged_user != user.id

    write_result = await runtime.run(
        "student_agent",
        ctx,
        [
            {
                "id": "call_write",
                "name": "create_personal_task",
                "arguments": {
                    "title": "复习数据结构",
                    "user_id": str(forged_user),
                    "tenant_id": str(forged_tenant),
                },
            }
        ],
        allowed_tools={"create_personal_task"},
    )
    assert write_result.results[0]["ok"] is True, write_result.results[0]
    assert len(write_result.pending_writes) == 1
    pending = write_result.pending_writes[0]
    assert pending["action_type"] == "create_personal_task"
    assert pending["payload"]["title"] == "复习数据结构"
    # P0-01（Batch1B）：payload 现为 handler 标准化后的完整草稿（含 description/时间等空值字段），
    # 身份字段仍必须由草案创建方按 ctx 注入，LLM 伪造值不得进入
    assert pending["payload"]["title"] == "复习数据结构"
    assert set(pending["payload"]) >= {"title"}
    assert "user_id" not in pending["payload"]
    assert "tenant_id" not in pending["payload"]

    await db_session.rollback()
    count = (
        await db_session.execute(
            select(func.count(PersonalTask.id)).where(PersonalTask.user_id == user.id)
        )
    ).scalar_one()
    assert count == 0


async def test_whitelist_and_role_violations_are_denied_with_audit(db_session):
    user = await _seed_student(db_session)
    runtime = ToolRuntime()
    ctx = _ctx(user)

    result = await runtime.run(
        "personal_assistant",
        ctx,
        [
            {"id": "call_outside", "name": "get_student_profile", "arguments": {}},
            {"id": "call_unknown", "name": "no_such_tool", "arguments": {}},
            {
                "id": "call_role",
                "name": "get_teaching_schedule",
                "arguments": {},
            },
        ],
        allowed_tools={"get_teaching_schedule"},
    )
    assert len(result.denied) == 3
    reasons = {item["tool_name"]: item for item in result.denied}
    # 白名单外：personal_assistant 默认白名单不含 get_student_profile
    assert reasons["get_student_profile"]["reason"] == "permission_denied"
    # 显式白名单放行但角色不符：STUDENT 不是 teacher 工具 allowed_roles
    assert reasons["get_teaching_schedule"]["reason"] == "permission_denied"
    assert reasons["get_teaching_schedule"]["role"] == "STUDENT"
    # 未注册工具的拒绝原因显式标记 unknown_tool
    assert reasons["no_such_tool"]["reason"] == "unknown_tool"
    for item in result.denied:
        assert item["message"] == "TOOL_PERMISSION_DENIED"

    errors = [entry["error"] for entry in result.results if entry["error"]]
    assert errors.count("TOOL_PERMISSION_DENIED") == 3
    assert all(entry["ok"] is False for entry in result.results)

    await db_session.rollback()
    rows = (
        await db_session.execute(
            select(AgentExecutionRecord).where(AgentExecutionRecord.status == "DENIED")
        )
    ).scalars().all()
    assert len(rows) == 3
    assert {row.tool_name for row in rows} == {
        "get_student_profile",
        "get_teaching_schedule",
        "no_such_tool",
    }
    for row in rows:
        assert row.permission_passed is False
        assert row.error_code == "TOOL_PERMISSION_DENIED"


async def test_read_tools_run_in_parallel_with_independent_sessions(db_session):
    user = await _seed_student(db_session)
    _register_slow_tool()
    _PARALLEL_TRACE["sessions"].clear()
    _PARALLEL_TRACE["starts"].clear()
    _PARALLEL_TRACE["ends"].clear()
    try:
        runtime = ToolRuntime()
        started = time.perf_counter()
        result = await runtime.run(
            "student_agent",
            _ctx(user),
            [
                {"id": "c1", "name": SLOW_TOOL, "arguments": {}},
                {"id": "c2", "name": SLOW_TOOL, "arguments": {}},
            ],
            allowed_tools={SLOW_TOOL},
        )
        elapsed = time.perf_counter() - started
    finally:
        _unregister_slow_tool()

    assert [entry["ok"] for entry in result.results] == [True, True]
    assert result.truncated is False
    assert len(_PARALLEL_TRACE["sessions"]) == 2
    # 独立 session：两个调用不复用同一会话对象
    assert _PARALLEL_TRACE["sessions"][0] != _PARALLEL_TRACE["sessions"][1]
    # 并行：总耗时接近单次（串行约 2 × 0.2s）
    assert elapsed < SLOW_TOOL_SECONDS * 1.8, elapsed
    assert abs(_PARALLEL_TRACE["starts"][0] - _PARALLEL_TRACE["starts"][1]) < 0.1


async def test_more_than_three_calls_are_truncated(db_session):
    user = await _seed_student(db_session)
    runtime = ToolRuntime()
    calls = [
        {"id": f"c{index}", "name": "datetime", "arguments": {}} for index in range(4)
    ]
    result = await runtime.run("personal_assistant", _ctx(user), calls)

    assert MAX_TOOL_CALLS == 3
    assert result.truncated is True
    assert len(result.results) == MAX_TOOL_CALLS
    assert len(result.events) == MAX_TOOL_CALLS * 2
    assert all(entry["ok"] for entry in result.results)
    assert [event["phase"] for event in result.events] == [
        "start",
        "end",
        "start",
        "end",
        "start",
        "end",
    ]