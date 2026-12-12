"""V1.1 个人任务中心与日程（T8 / C-PERSONAL-TASK@1）。

- REQ-TASK-01：非法状态流转 409 INVALID_TASK_STATE。
- REQ-TASK-02：draft 幂等（`(user_id, idempotency_key)` 部分唯一），并发仅 1 行；未装配执行器
  confirm → 400，不假成功（personal_tasks 不变、agent_execution_records 0 行）。
- REQ-TASK-03：reap_stale_personal_tasks 5 分钟阈值 + 幂等，verification_passed 不写。
- REQ-TASK-04：allow_conflict=false 时与 sim_courses / 已有日程冲突 409 SCHEDULE_CONFLICT。
"""

import asyncio
import uuid
from datetime import date, datetime, time, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from app.common.exceptions import BadRequestError
from app.core.database import SessionLocal
from app.models import (
    AgentExecutionRecord,
    PersonalSchedule,
    PersonalTask,
    SimCourse,
    SimCourseEnrollment,
    User,
)
from app.modules.personal.task_service import (
    InvalidTaskStateError,
    PersonalTaskService,
    reap_stale_personal_tasks,
)
from tests.conftest import insert_user, login_headers, register_user

pytestmark = pytest.mark.anyio

TZ = timezone(timedelta(hours=8))

_DRAFT_PAYLOAD = {
    "mode": "draft",
    "title": "宿舍报修：水管漏水",
    "source_type": "AGENT",
    "task_category": "REPAIR",
    "pending_action_type": "create_repair_request",
    "pending_action_payload": {
        "building": "1 栋",
        "room": "101",
        "description": "卫生间水管漏水",
    },
}


async def _student(client, db_session, email: str) -> tuple[User, dict]:
    await register_user(client, email)
    headers = await login_headers(client, email)
    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
    return user, headers


async def _create_manual(client, headers, *, title: str = "手动待办") -> dict:
    resp = await client.post(
        "/api/v1/personal/tasks",
        json={"mode": "manual", "title": title, "task_category": "TODO"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def test_manual_task_create_list_and_execution_records(client, db_session):
    _, headers = await _student(client, db_session, "v11-task@test.edu")
    task = await _create_manual(client, headers)
    assert task["status"] == "pending"
    assert task["source_type"] == "MANUAL"

    listed = await client.get("/api/v1/personal/tasks", headers=headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["total"] == 1

    detail = await client.get(f"/api/v1/personal/tasks/{task['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["status"] == "pending"

    records = await client.get("/api/v1/personal/execution-records", headers=headers)
    assert records.status_code == 200, records.text
    assert records.json()["data"]["total"] == 0


async def test_invalid_state_transition_returns_409(client, db_session):
    user, headers = await _student(client, db_session, "v11-task-state@test.edu")
    task = await _create_manual(client, headers)

    completed = await client.patch(
        f"/api/v1/personal/tasks/{task['id']}",
        json={"status": "completed"},
        headers=headers,
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["data"]["status"] == "completed"

    user_id = user.id
    await db_session.rollback()
    user = await db_session.get(User, user_id)
    service = PersonalTaskService(db_session, user)
    with pytest.raises(InvalidTaskStateError) as exc_info:
        await service.transition(uuid.UUID(task["id"]), "running")
    assert exc_info.value.http_status == 409
    assert exc_info.value.code == "INVALID_TASK_STATE"

    # 终态取消同样非法
    cancelled = await client.post(
        f"/api/v1/personal/tasks/{task['id']}/cancel", headers=headers
    )
    assert cancelled.status_code == 409
    assert cancelled.json()["code"] == "INVALID_TASK_STATE"


async def test_draft_confirm_without_executor_returns_400_without_fake_success(db_session):
    """服务层单测：``confirm_executor=None`` 时 confirm 仍返回 400 且不假成功（REQ-TX-04）。

    T7 已为 HTTP ``/confirm`` 注入执行器，故本用例不得走 HTTP，只校验服务层守卫语义。
    """
    user = await insert_user(
        db_session,
        email=f"v11-task-confirm-{uuid.uuid4().hex[:8]}@test.edu",
        role="STUDENT",
    )
    service = PersonalTaskService(db_session, user)
    draft = await service.create_draft(
        title="宿舍报修：水管漏水",
        pending_action_type="create_repair_request",
        pending_action_payload={
            "building": "1 栋",
            "room": "101",
            "description": "卫生间水管漏水",
        },
        source_type="AGENT",
        task_category="REPAIR",
    )
    assert draft.status == "awaiting_confirmation"
    nonce = draft.confirmation.nonce
    assert nonce

    with pytest.raises(BadRequestError) as exc_info:
        await service.confirm_task(draft.id, confirmation_nonce=nonce)
    assert exc_info.value.http_status == 400
    assert exc_info.value.code == "BAD_REQUEST"

    task = (
        await db_session.execute(
            select(PersonalTask)
            .where(PersonalTask.id == draft.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert task.status == "awaiting_confirmation"
    assert task.confirmation_nonce == nonce
    assert task.result_payload is None

    records = await db_session.execute(select(func.count(AgentExecutionRecord.id)))
    assert records.scalar_one() == 0


async def test_draft_idempotent_sequential_returns_duplicate(client, db_session):
    user, headers = await _student(client, db_session, "v11-task-idem@test.edu")
    user_id = user.id

    first = await client.post(
        "/api/v1/personal/tasks", json=_DRAFT_PAYLOAD, headers=headers
    )
    assert first.status_code == 201, first.text
    second = await client.post(
        "/api/v1/personal/tasks", json=_DRAFT_PAYLOAD, headers=headers
    )
    assert second.status_code == 201, second.text
    assert second.json()["data"]["id"] == first.json()["data"]["id"]
    assert second.json()["data"]["duplicate"] is True

    await db_session.rollback()
    count = (
        await db_session.execute(
            select(func.count(PersonalTask.id)).where(PersonalTask.user_id == user_id)
        )
    ).scalar_one()
    assert count == 1


async def test_draft_concurrent_creation_keeps_single_row(db_session):
    user = await insert_user(
        db_session, email=f"v11-task-race-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )
    user_id = user.id

    async def _create_once():
        async with SessionLocal() as session:
            user_row = await session.get(User, user_id)
            service = PersonalTaskService(session, user_row)
            return await service.create_draft(
                title="并发草案",
                pending_action_type="create_repair_request",
                pending_action_payload={"building": "2 栋", "room": "202"},
                source_type="AGENT",
                task_category="REPAIR",
            )

    results = await asyncio.gather(_create_once(), _create_once())
    assert results[0].id == results[1].id
    assert sum(1 for result in results if result.duplicate) == 1, [r.duplicate for r in results]

    await db_session.rollback()
    count = (
        await db_session.execute(
            select(func.count(PersonalTask.id)).where(PersonalTask.user_id == user_id)
        )
    ).scalar_one()
    assert count == 1


async def test_reap_stale_tasks_threshold_and_idempotent(db_session):
    user = await insert_user(
        db_session, email=f"v11-task-reap-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )
    stale = PersonalTask(
        tenant_id=user.tenant_id,
        user_id=user.id,
        source_type="AGENT",
        task_category="REPAIR",
        title="超时任务",
        status="running",
    )
    fresh = PersonalTask(
        tenant_id=user.tenant_id,
        user_id=user.id,
        source_type="AGENT",
        task_category="REPAIR",
        title="新任务",
        status="running",
    )
    db_session.add_all([stale, fresh])
    await db_session.commit()
    stale_id, fresh_id = stale.id, fresh.id

    now = datetime.now(tz=TZ)
    await db_session.execute(
        update(PersonalTask)
        .where(PersonalTask.id == stale.id)
        .values(updated_at=now - timedelta(seconds=301))
    )
    await db_session.execute(
        update(PersonalTask)
        .where(PersonalTask.id == fresh.id)
        .values(updated_at=now - timedelta(seconds=60))
    )
    await db_session.commit()

    first = await reap_stale_personal_tasks(None, threshold_seconds=300, session=db_session)
    assert first == {"reaped": 1, "threshold_seconds": 300}

    db_session.expire_all()
    rows = (
        await db_session.execute(
            select(PersonalTask)
            .where(PersonalTask.id.in_([stale_id, fresh_id]))
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    current = {row.id: row for row in rows}
    assert current[stale_id].status == "failed"
    assert current[stale_id].error_message == "execution_timeout"
    assert current[fresh_id].status == "running"

    second = await reap_stale_personal_tasks(None, threshold_seconds=300, session=db_session)
    assert second["reaped"] == 0

    records = await db_session.execute(select(func.count(AgentExecutionRecord.id)))
    assert records.scalar_one() == 0


async def _seed_course_conflicting(db_session, user) -> SimCourse:
    course = SimCourse(
        tenant_id=user.tenant_id,
        course_code="V11-CS101",
        course_name="数据结构",
        semester="2026-2027-1",
        weekday=1,
        start_time=time(8, 0),
        end_time=time(9, 40),
    )
    db_session.add(course)
    await db_session.commit()
    await db_session.refresh(course)
    db_session.add(
        SimCourseEnrollment(
            tenant_id=user.tenant_id,
            student_id=user.id,
            course_id=course.id,
            semester="2026-2027-1",
        )
    )
    await db_session.commit()
    return course


def _monday_inside_semester() -> date:
    base = date(2026, 9, 7)
    return base + timedelta(days=(0 - base.weekday()) % 7)


async def test_schedule_conflict_with_course_returns_409(client, db_session):
    user, headers = await _student(client, db_session, "v11-task-course@test.edu")
    await _seed_course_conflicting(db_session, user)

    day = _monday_inside_semester()
    start_at = datetime.combine(day, time(8, 30), tzinfo=TZ)
    end_at = datetime.combine(day, time(9, 0), tzinfo=TZ)
    payload = {
        "schedule_type": "STUDY",
        "title": "自习",
        "start_at": start_at.isoformat(),
        "end_at": end_at.isoformat(),
    }

    blocked = await client.post("/api/v1/personal/schedules", json=payload, headers=headers)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == "SCHEDULE_CONFLICT"

    await db_session.rollback()
    count = (
        await db_session.execute(select(func.count(PersonalSchedule.id)))
    ).scalar_one()
    assert count == 0

    allowed = await client.post(
        "/api/v1/personal/schedules",
        json={**payload, "allow_conflict": True},
        headers=headers,
    )
    assert allowed.status_code == 201, allowed.text
    conflicts = allowed.json()["data"]["conflicts"]
    assert conflicts and conflicts[0]["kind"] == "course"


async def test_schedule_conflict_with_existing_schedule_returns_409(client, db_session):
    _, headers = await _student(client, db_session, "v11-task-schedule@test.edu")
    day = _monday_inside_semester()
    first = {
        "schedule_type": "MEETING",
        "title": "班会",
        "start_at": datetime.combine(day, time(9, 0), tzinfo=TZ).isoformat(),
        "end_at": datetime.combine(day, time(10, 0), tzinfo=TZ).isoformat(),
    }
    created = await client.post("/api/v1/personal/schedules", json=first, headers=headers)
    assert created.status_code == 201, created.text

    overlapping = {
        "schedule_type": "STUDY",
        "title": "自习",
        "start_at": datetime.combine(day, time(9, 30), tzinfo=TZ).isoformat(),
        "end_at": datetime.combine(day, time(10, 30), tzinfo=TZ).isoformat(),
    }
    blocked = await client.post(
        "/api/v1/personal/schedules", json=overlapping, headers=headers
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "SCHEDULE_CONFLICT"

    await db_session.rollback()
    count = (
        await db_session.execute(select(func.count(PersonalSchedule.id)))
    ).scalar_one()
    assert count == 1