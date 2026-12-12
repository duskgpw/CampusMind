"""V1.1 P0-07 业务闭环测试（C-CLOSURE@1 / REQ-FLOW-01~05）。

覆盖 design.md §1.6：
- 学生学习计划 `draft → confirm` 单事务写 `personal_tasks(completed)` +
  `personal_schedules` + `agent_execution_records(verification_passed=true)`；
- `CLASS_NOTICE` 发布后收件行数 = 班级学生数，学生读接口可见且未读；
- `ASSIGNMENT_REMINDER` 经已登记的 `publish_class_notice`（`notice_type="ASSIGNMENT_REMINDER"`），
  收件仅 missing/late；
- 报修 `RP-` 单号、`action_type` 完整（>20 字符）；同 task 二次 409、跨 task 同业务键
  200 `duplicate=true`；
- 学生确认教师动作 → 403 TOOL_PERMISSION_DENIED 且业务表 0 增长。
"""

import uuid

import pytest
from sqlalchemy import func, select, update

from app.models import (
    AgentExecutionRecord,
    BusinessNotification,
    BusinessNotificationRecipient,
    BusinessRepairOrder,
    PersonalProfile,
    PersonalSchedule,
    PersonalTask,
    User,
)
from app.modules.campus_sim.models import BusinessAssignment, SimClass
from app.modules.campus_sim.seed_data import DEMO_EMAILS, seed_v11_demo
from tests.conftest import TEST_TENANT_CODE, Tenant, login_headers

pytestmark = pytest.mark.anyio

DEMO_PASSWORD = "Demo@12345"


async def _seed_env(db_session) -> dict:
    await db_session.rollback()
    tenant_id = (
        await db_session.execute(select(Tenant).where(Tenant.code == TEST_TENANT_CODE))
    ).scalar_one().id
    await seed_v11_demo(db_session, tenant_id=tenant_id)
    await db_session.rollback()

    user_ids = {
        email: uid
        for email, uid in (
            await db_session.execute(
                select(User.email, User.id).where(User.email.in_(DEMO_EMAILS))
            )
        ).all()
    }
    class_ids = {
        code: cid
        for code, cid in (
            await db_session.execute(
                select(SimClass.class_code, SimClass.id).where(SimClass.tenant_id == tenant_id)
            )
        ).all()
    }
    assignment_ids = {
        title: aid
        for title, aid in (
            await db_session.execute(
                select(BusinessAssignment.title, BusinessAssignment.id).where(
                    BusinessAssignment.tenant_id == tenant_id
                )
            )
        ).all()
    }
    return {
        "tenant_id": tenant_id,
        "user_ids": user_ids,
        "class_ids": class_ids,
        "assignment_ids": assignment_ids,
    }


async def _demo_headers(client, email: str) -> dict:
    return await login_headers(client, email, password=DEMO_PASSWORD)


async def _create_draft(
    client, headers, *, action_type: str, payload: dict, task_category: str, title: str
) -> dict:
    resp = await client.post(
        "/api/v1/personal/tasks",
        json={
            "mode": "draft",
            "title": title,
            "source_type": "AGENT",
            "task_category": task_category,
            "pending_action_type": action_type,
            "pending_action_payload": payload,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


async def _load_task(db_session, task_id: str) -> PersonalTask:
    await db_session.rollback()
    return (
        await db_session.execute(
            select(PersonalTask)
            .where(PersonalTask.id == uuid.UUID(task_id))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _records(db_session, task_id: str) -> list[AgentExecutionRecord]:
    await db_session.rollback()
    return list(
        (
            await db_session.execute(
                select(AgentExecutionRecord).where(
                    AgentExecutionRecord.task_id == uuid.UUID(task_id)
                )
            )
        ).scalars().all()
    )


async def _count(db_session, model, *conditions) -> int:
    await db_session.rollback()
    return (
        await db_session.execute(select(func.count()).select_from(model).where(*conditions))
    ).scalar_one()


async def test_study_plan_cycle_completes_task_schedule_and_audit(client, db_session):
    ctx = await _seed_env(db_session)
    student = await _demo_headers(client, "student1@ynufe.edu.cn")
    student_id = ctx["user_ids"]["student1@ynufe.edu.cn"]

    draft = await _create_draft(
        client,
        student,
        action_type="create_study_plan",
        payload={
            "title": "期中复习计划",
            "description": "按课表安排两周复习",
            "plan_items": [
                {
                    "description": "数据结构复习",
                    "start_at": "2027-01-02T19:00:00+08:00",
                    "end_at": "2027-01-02T21:00:00+08:00",
                },
                {
                    "description": "操作系统复习",
                    "start_at": "2027-01-03T19:00:00+08:00",
                    "end_at": "2027-01-03T21:00:00+08:00",
                },
            ],
        },
        task_category="STUDY_PLAN",
        title="期中复习计划",
    )

    confirmed = await client.post(
        "/api/v1/student/study-plans/confirm",
        json={"task_id": draft["id"], "confirmation_nonce": draft["confirmation"]["nonce"]},
        headers=student,
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["data"]["status"] == "completed"

    task = await _load_task(db_session, draft["id"])
    assert task.status == "completed"
    assert task.confirmation_nonce is None

    schedules = list(
        (
            await db_session.execute(
                select(PersonalSchedule).where(
                    PersonalSchedule.task_id == uuid.UUID(draft["id"]),
                    PersonalSchedule.user_id == student_id,
                )
            )
        ).scalars().all()
    )
    assert len(schedules) == 2
    assert {row.schedule_type for row in schedules} == {"STUDY_PLAN"}
    assert {row.status for row in schedules} == {"active"}

    records = await _records(db_session, draft["id"])
    assert len(records) == 1
    record = records[0]
    assert record.status == "completed"
    assert record.verification_passed is True
    assert record.action_type == "create_study_plan"
    assert record.tool_name == "create_study_plan"


async def test_class_notice_cycle_recipients_equal_class_roster(client, db_session):
    ctx = await _seed_env(db_session)
    teacher = await _demo_headers(client, "teacher1@ynufe.edu.cn")
    class_id = ctx["class_ids"]["SIM-2024-CS-01"]

    draft = await _create_draft(
        client,
        teacher,
        action_type="publish_class_notice",
        payload={
            "notice_type": "CLASS_NOTICE",
            "target_class_id": str(class_id),
            "title": "本周班会通知",
            "notice_content": "周五下午三点在博远楼 A201 召开班会，请全体同学参加。",
        },
        task_category="NOTICE",
        title="发布班级通知",
    )

    published = await client.post(
        "/api/v1/teacher/notifications",
        json={"task_id": draft["id"], "confirmation_nonce": draft["confirmation"]["nonce"]},
        headers=teacher,
    )
    assert published.status_code == 200, published.text

    await db_session.rollback()
    notification = (
        await db_session.execute(
            select(BusinessNotification).where(
                BusinessNotification.task_id == uuid.UUID(draft["id"])
            )
        )
    ).scalar_one()
    assert notification.status == "published"
    assert notification.notice_type == "CLASS_NOTICE"
    assert notification.sender_id == ctx["user_ids"]["teacher1@ynufe.edu.cn"]
    # rollback（_count 内部）会让 ORM 对象过期，先把标量取出
    notification_id = notification.id
    recipient_count = notification.recipient_count

    roster_count = await _count(
        db_session,
        PersonalProfile,
        PersonalProfile.tenant_id == ctx["tenant_id"],
        PersonalProfile.class_id == class_id,
        PersonalProfile.profile_type == "STUDENT",
    )
    assert roster_count == 3
    recipient_rows = await _count(
        db_session,
        BusinessNotificationRecipient,
        BusinessNotificationRecipient.notification_id == notification_id,
    )
    assert recipient_rows == roster_count
    assert recipient_count == roster_count

    recipient_ids = set(
        (
            await db_session.execute(
                select(BusinessNotificationRecipient.recipient_user_id).where(
                    BusinessNotificationRecipient.notification_id == notification_id
                )
            )
        ).scalars().all()
    )
    assert recipient_ids == {
        ctx["user_ids"]["student1@ynufe.edu.cn"],
        ctx["user_ids"]["student2@ynufe.edu.cn"],
        ctx["user_ids"]["student3@ynufe.edu.cn"],
    }

    # 学生读接口可见且未读；非本班学生不可见
    student = await _demo_headers(client, "student1@ynufe.edu.cn")
    listed = await client.get("/api/v1/personal/notifications", headers=student)
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["total"] == 1
    item = listed.json()["data"]["items"][0]
    assert item["title"] == "本周班会通知"
    assert item["notice_type"] == "CLASS_NOTICE"
    assert item["read_at"] is None

    other = await _demo_headers(client, "student4@ynufe.edu.cn")
    other_listed = await client.get("/api/v1/personal/notifications", headers=other)
    assert other_listed.json()["data"]["total"] == 0

    teacher_listed = await client.get("/api/v1/teacher/notifications", headers=teacher)
    assert teacher_listed.json()["data"]["total"] == 1


async def test_assignment_reminder_cycle_targets_only_missing_or_late(client, db_session):
    ctx = await _seed_env(db_session)
    teacher = await _demo_headers(client, "teacher1@ynufe.edu.cn")
    assignment_id = ctx["assignment_ids"]["课程设计一：线性表应用"]

    draft = await _create_draft(
        client,
        teacher,
        action_type="publish_class_notice",
        payload={
            "notice_type": "ASSIGNMENT_REMINDER",
            "assignment_id": str(assignment_id),
            "title": "《课程设计一》提交提醒",
            "notice_content": "请尚未提交的同学尽快补交，逾期将影响平时成绩。",
        },
        task_category="NOTICE",
        title="作业提交提醒",
    )

    published = await client.post(
        "/api/v1/teacher/notifications",
        json={"task_id": draft["id"], "confirmation_nonce": draft["confirmation"]["nonce"]},
        headers=teacher,
    )
    assert published.status_code == 200, published.text

    await db_session.rollback()
    notification = (
        await db_session.execute(
            select(BusinessNotification).where(
                BusinessNotification.task_id == uuid.UUID(draft["id"])
            )
        )
    ).scalar_one()
    assert notification.notice_type == "ASSIGNMENT_REMINDER"

    recipient_ids = set(
        (
            await db_session.execute(
                select(BusinessNotificationRecipient.recipient_user_id).where(
                    BusinessNotificationRecipient.notification_id == notification.id
                )
            )
        ).scalars().all()
    )
    # S002=late、S003=missing；S001 已交 → 0 行
    assert recipient_ids == {
        ctx["user_ids"]["student2@ynufe.edu.cn"],
        ctx["user_ids"]["student3@ynufe.edu.cn"],
    }
    assert notification.recipient_count == 2

    submitted = await _demo_headers(client, "student1@ynufe.edu.cn")
    assert (await client.get("/api/v1/personal/notifications", headers=submitted)).json()[
        "data"
    ]["total"] == 0

    late = await _demo_headers(client, "student2@ynufe.edu.cn")
    late_listed = await client.get("/api/v1/personal/notifications", headers=late)
    assert late_listed.json()["data"]["total"] == 1
    assert late_listed.json()["data"]["items"][0]["read_at"] is None


async def test_repair_cycle_order_no_action_type_and_idempotency(client, db_session):
    ctx = await _seed_env(db_session)
    student = await _demo_headers(client, "student1@ynufe.edu.cn")
    student_id = ctx["user_ids"]["student1@ynufe.edu.cn"]
    payload = {
        "building": "荟华苑",
        "room": "101",
        "category": "水电",
        "description": "卫生间水管漏水，需要维修",
    }

    first = await _create_draft(
        client,
        student,
        action_type="create_repair_request",
        payload=payload,
        task_category="REPAIR",
        title="宿舍报修：水管漏水",
    )
    confirmed = await client.post(
        "/api/v1/student/repair-orders",
        json={"task_id": first["id"], "confirmation_nonce": first["confirmation"]["nonce"]},
        headers=student,
    )
    assert confirmed.status_code == 200, confirmed.text
    data = confirmed.json()["data"]
    assert data["status"] == "completed"
    assert data["duplicate"] is False
    order_no = data["result_payload"]["order_no"]
    assert order_no and order_no.startswith("RP-")

    await db_session.rollback()
    order = (
        await db_session.execute(
            select(BusinessRepairOrder).where(
                BusinessRepairOrder.student_id == student_id
            )
        )
    ).scalar_one()
    assert order.order_no == order_no
    assert order.status == "submitted"
    assert order.task_id == uuid.UUID(first["id"])

    records = await _records(db_session, first["id"])
    assert len(records) == 1
    record = records[0]
    assert record.verification_passed is True
    # T1/T11：action_type 扩至 64，完整动作名（22 字符）不截断
    assert record.action_type == "create_repair_request"
    assert len(record.action_type) > 20

    repeated = await client.post(
        "/api/v1/student/repair-orders",
        json={"task_id": first["id"], "confirmation_nonce": first["confirmation"]["nonce"]},
        headers=student,
    )
    assert repeated.status_code == 409, repeated.text
    assert repeated.json()["code"] == "DUPLICATE_SUBMISSION"

    # 跨 task 同业务键：释放首次任务的幂等键占用后重新发起 → 200 duplicate=true
    await db_session.execute(
        update(PersonalTask)
        .where(PersonalTask.id == uuid.UUID(first["id"]))
        .values(idempotency_key=None)
    )
    await db_session.commit()

    second = await _create_draft(
        client,
        student,
        action_type="create_repair_request",
        payload=payload,
        task_category="REPAIR",
        title="宿舍报修：水管漏水（再次）",
    )
    assert second["id"] != first["id"]

    second_done = await client.post(
        "/api/v1/student/repair-orders",
        json={"task_id": second["id"], "confirmation_nonce": second["confirmation"]["nonce"]},
        headers=student,
    )
    assert second_done.status_code == 200, second_done.text
    second_data = second_done.json()["data"]
    assert second_data["duplicate"] is True
    assert second_data["result_payload"]["order_no"] == order_no

    assert (
        await _count(
            db_session,
            BusinessRepairOrder,
            BusinessRepairOrder.student_id == student_id,
        )
        == 1
    )


async def test_student_confirming_teacher_action_is_denied_without_business_rows(
    client, db_session
):
    ctx = await _seed_env(db_session)
    student = await _demo_headers(client, "student1@ynufe.edu.cn")

    draft = await _create_draft(
        client,
        student,
        action_type="publish_class_notice",
        payload={
            "notice_type": "CLASS_NOTICE",
            "target_class_id": str(ctx["class_ids"]["SIM-2024-CS-01"]),
            "title": "越权尝试发布通知",
            "notice_content": "学生不得直接发布班级通知。",
        },
        task_category="NOTICE",
        title="越权尝试发布通知",
    )

    denied = await client.post(
        f"/api/v1/personal/tasks/{draft['id']}/confirm",
        json={"confirmation_nonce": draft["confirmation"]["nonce"]},
        headers=student,
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["code"] == "TOOL_PERMISSION_DENIED"

    task = await _load_task(db_session, draft["id"])
    assert task.status == "awaiting_confirmation"
    assert task.confirmation_nonce == draft["confirmation"]["nonce"]

    records = await _records(db_session, draft["id"])
    assert len(records) == 1
    assert records[0].status == "DENIED"
    assert records[0].permission_passed is False
    assert records[0].error_code == "TOOL_PERMISSION_DENIED"

    assert await _count(db_session, BusinessNotification) == 0
    assert await _count(db_session, BusinessNotificationRecipient) == 0
    assert await _count(db_session, BusinessRepairOrder) == 0