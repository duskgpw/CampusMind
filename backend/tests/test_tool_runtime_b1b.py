"""Batch 1B P0-01：ToolRuntime 写工具先跑 handler 校验再建草案。

覆盖：
- 6 个写工具经 runtime 驱动：handler 完成补全/预检/标准化后才产出 ``pending_writes``；
- 报修草案带出档案楼栋/房号，奖学金草案附资格快照；
- 草案经 ``confirm`` 后真实落库（日程 / 任务 / 报修 / 通知 / 奖学金）；
- 教师越权班级在草稿阶段即拒（``ok=false`` + ``TOOL_PERMISSION_DENIED``，不生成草案）；
- handler 参数校验失败返回 ``INVALID_ARGUMENT`` 且不生成草案。
"""

import uuid

import pytest
from sqlalchemy import func, select

from app.models import (
    BusinessApplication,
    BusinessNotification,
    BusinessRepairOrder,
    PersonalSchedule,
    PersonalTask,
    Tenant,
    User,
)
from app.modules.campus_sim.models import SimClass
from app.modules.campus_sim.seed_data import seed_v11_demo
from app.modules.chat.tools.runtime import ToolRuntime
from tests.conftest import TEST_TENANT_CODE, login_headers

pytestmark = pytest.mark.anyio

DEMO_PASSWORD = "Demo@12345"
STUDENT_EMAIL = "student1@ynufe.edu.cn"
TEACHER_EMAIL = "teacher1@ynufe.edu.cn"

_CATEGORY_BY_ACTION = {
    "create_study_plan": "STUDY_PLAN",
    "create_personal_task": "TODO",
    "create_teaching_task": "TEACHING",
    "publish_class_notice": "NOTICE",
    "create_repair_request": "REPAIR",
    "apply_scholarship": "SCHOLARSHIP",
}

# 工具名与业务动作名不完全一致（报修工具 submit_repair_order → 动作 create_repair_request）
_ACTION_BY_TOOL = {"submit_repair_order": "create_repair_request"}

_CONFIRM_PATH = {
    "create_study_plan": "/api/v1/student/study-plans/confirm",
    "submit_repair_order": "/api/v1/student/repair-orders",
    "publish_class_notice": "/api/v1/teacher/notifications",
}


async def _seed_env(db_session) -> dict:
    await db_session.rollback()
    tenant_id = (
        await db_session.execute(select(Tenant).where(Tenant.code == TEST_TENANT_CODE))
    ).scalar_one().id
    await seed_v11_demo(db_session, tenant_id=tenant_id)
    await db_session.rollback()

    users = {
        user.email: user
        for user in (
            await db_session.execute(
                select(User).where(User.email.in_([STUDENT_EMAIL, TEACHER_EMAIL]))
            )
        ).scalars().all()
    }
    class_ids = {
        code: cid
        for code, cid in (
            await db_session.execute(
                select(SimClass.class_code, SimClass.id).where(SimClass.tenant_id == tenant_id)
            )
        ).all()
    }
    return {"tenant_id": tenant_id, "users": users, "class_ids": class_ids}


def _ctx(user) -> object:
    return type(
        "Ctx",
        (),
        {"user": type("U", (), {"id": user.id, "tenant_id": user.tenant_id, "role": user.role})()},
    )()


async def _run_write(runtime: ToolRuntime, user, tool_name: str, args: dict):
    return await runtime.run(
        "student_agent" if user.role == "STUDENT" else "teacher_agent",
        _ctx(user),
        [{"id": f"call_{tool_name}", "name": tool_name, "arguments": args}],
        allowed_tools={tool_name},
    )


async def _create_draft(client, headers, pending: dict) -> dict:
    resp = await client.post(
        "/api/v1/personal/tasks",
        json={
            "mode": "draft",
            "title": pending["title"],
            "source_type": "AGENT",
            "task_category": _CATEGORY_BY_ACTION[pending["action_type"]],
            "pending_action_type": pending["action_type"],
            "pending_action_payload": pending["payload"],
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def _confirm(client, headers, draft: dict, action_type: str):
    path = _CONFIRM_PATH.get(action_type, f"/api/v1/personal/tasks/{draft['id']}/confirm")
    return await client.post(
        path,
        json={
            "task_id": draft["id"],
            "confirmation_nonce": draft["confirmation"]["nonce"],
        },
        headers=headers,
    )


async def _count(db_session, model, *conditions) -> int:
    await db_session.rollback()
    return (
        await db_session.execute(select(func.count()).select_from(model).where(*conditions))
    ).scalar_one()


async def test_six_write_tools_validate_via_handler_then_persist_after_confirm(
    client, db_session
):
    env = await _seed_env(db_session)
    student = env["users"][STUDENT_EMAIL]
    teacher = env["users"][TEACHER_EMAIL]
    student_id = student.id
    teacher_id = teacher.id
    class_id = env["class_ids"]["SIM-2024-CS-01"]
    runtime = ToolRuntime()

    scenarios = (
        (
            student,
            "create_study_plan",
            {
                "title": "期中复习计划",
                "plan_items": [
                    {
                        "start_at": "2027-01-02T19:00:00+08:00",
                        "end_at": "2027-01-02T21:00:00+08:00",
                        "description": "数据结构复习",
                    },
                    {
                        "start_at": "2027-01-03T19:00:00+08:00",
                        "end_at": "2027-01-03T21:00:00+08:00",
                        "description": "操作系统复习",
                    },
                ],
            },
        ),
        (
            student,
            "create_personal_task",
            {"title": "整理实验报告", "task_category": "todo", "priority": "high"},
        ),
        (
            student,
            "submit_repair_order",
            {"category": "水电", "description": "卫生间水管漏水"},
        ),
        (
            student,
            "apply_scholarship",
            {"title": "国家励志奖学金", "statement": "家庭经济困难且成绩优良。"},
        ),
        (teacher, "create_teaching_task", {"title": "批改课程设计一"}),
        (
            teacher,
            "publish_class_notice",
            {
                "notice_type": "CLASS_NOTICE",
                "target_class_id": str(class_id),
                "title": "本周班会通知",
                "notice_content": "周五下午三点在博远楼 A201 召开班会。",
            },
        ),
    )

    headers = {
        STUDENT_EMAIL: await login_headers(client, STUDENT_EMAIL, password=DEMO_PASSWORD),
        TEACHER_EMAIL: await login_headers(client, TEACHER_EMAIL, password=DEMO_PASSWORD),
    }
    draft_ids: dict[str, str] = {}

    for user, tool_name, args in scenarios:
        run = await _run_write(runtime, user, tool_name, args)
        assert run.results[0]["ok"] is True, (tool_name, run.results[0])
        assert run.results[0]["error"] is None
        assert len(run.pending_writes) == 1, tool_name
        pending = run.pending_writes[0]
        assert pending["tool_name"] == tool_name
        assert pending["action_type"] == _ACTION_BY_TOOL.get(tool_name, tool_name)

        if tool_name == "submit_repair_order":
            assert pending["payload"]["building"] == "荟华苑"
            assert pending["payload"]["room"] == "101"
        elif tool_name == "apply_scholarship":
            eligibility = pending["payload"]["eligibility_result"]
            assert eligibility
            assert "gpa_average" in eligibility
            assert "has_disciplinary_penalty" in eligibility
        elif tool_name == "create_study_plan":
            assert len(pending["payload"]["plan_items"]) == 2
        elif tool_name == "create_personal_task":
            assert pending["payload"]["task_category"] == "TODO"
            assert pending["payload"]["priority"] == "HIGH"
        elif tool_name == "create_teaching_task":
            assert pending["payload"]["task_category"] == "TEACHING"

        draft = await _create_draft(client, headers[user.email], pending)
        confirmed = await _confirm(client, headers[user.email], draft, tool_name)
        assert confirmed.status_code == 200, (tool_name, confirmed.text)
        assert confirmed.json()["data"]["status"] == "completed"
        draft_ids[tool_name] = draft["id"]

    schedules = list(
        (
            await db_session.execute(
                select(PersonalSchedule).where(
                    PersonalSchedule.task_id == uuid.UUID(draft_ids["create_study_plan"])
                )
            )
        ).scalars().all()
    )
    assert len(schedules) == 2
    assert {row.schedule_type for row in schedules} == {"STUDY"}

    completed_tasks = await _count(
        db_session,
        PersonalTask,
        PersonalTask.user_id.in_([student_id, teacher_id]),
        PersonalTask.status == "completed",
    )
    assert completed_tasks == 6

    assert (
        await _count(
            db_session, BusinessRepairOrder, BusinessRepairOrder.student_id == student_id
        )
        == 1
    )
    assert await _count(db_session, BusinessNotification) == 1
    assert (
        await _count(
            db_session,
            BusinessApplication,
            BusinessApplication.user_id == student_id,
            BusinessApplication.app_type == "SCHOLARSHIP",
        )
        == 1
    )


async def test_teacher_out_of_scope_class_notice_rejected_before_pending(db_session):
    env = await _seed_env(db_session)
    teacher = env["users"][TEACHER_EMAIL]
    teacher_id = teacher.id
    other_class_id = env["class_ids"]["SIM-2024-AI-01"]
    runtime = ToolRuntime()

    run = await _run_write(
        runtime,
        teacher,
        "publish_class_notice",
        {
            "notice_type": "CLASS_NOTICE",
            "target_class_id": str(other_class_id),
            "title": "越权班级通知",
            "notice_content": "不属于本人任职班级。",
        },
    )

    assert run.results[0]["ok"] is False
    assert run.results[0]["error"] == "TOOL_PERMISSION_DENIED"
    assert run.pending_writes == []
    assert run.events[-1]["summary"] == "TOOL_PERMISSION_DENIED"
    assert (
        await _count(
            db_session,
            PersonalTask,
            PersonalTask.user_id == teacher_id,
            PersonalTask.pending_action_type == "publish_class_notice",
        )
        == 0
    )


async def test_handler_validation_failure_returns_error_without_pending(db_session):
    env = await _seed_env(db_session)
    student = env["users"][STUDENT_EMAIL]
    runtime = ToolRuntime()

    empty_plan = await _run_write(
        runtime,
        student,
        "create_study_plan",
        {"title": "空计划", "plan_items": []},
    )
    assert empty_plan.results[0]["ok"] is False
    assert empty_plan.results[0]["error"] == "INVALID_ARGUMENT"
    assert empty_plan.pending_writes == []

    missing_description = await _run_write(
        runtime,
        student,
        "submit_repair_order",
        {"category": "水电"},
    )
    assert missing_description.results[0]["ok"] is False
    assert missing_description.results[0]["error"] == "INVALID_ARGUMENT"
    assert missing_description.pending_writes == []