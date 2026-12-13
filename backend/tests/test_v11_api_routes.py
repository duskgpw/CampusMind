"""V1.1 P0-07 学生/教师/管理端业务路由测试（C-STUDENT-ROUTES@1 / C-TEACHER-ROUTES@1 / C-ADMIN-CONTRACT@1）。

覆盖 design.md §1.4 / §1.5：
- 学生只读端点本人过滤（他人数据不返回，客户端传 student_id 无入口）；教师只读端点本人过滤；
- 跨用户任务资源 404；
- 4 个薄转发端点缺 task_id/nonce → 409 CONFIRMATION_REQUIRED；
- 作业提醒归属前置（不存在 404、非本人 403、缺 task_id 409）；
- 催交端点对齐已注册动作 `publish_class_notice`+`ASSIGNMENT_REMINDER`，确认可正常落地；
- 管理端 PATCH 404/成功、reconcile 幂等。

T6 之前 4 类新路由未在 `main.py` 装配，测试进程内幂等挂载（装配后自动跳过）。
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.main import app
from app.models import AgentExecutionRecord, BusinessNotification, PersonalTask, User
from app.modules.campus_sim.models import BusinessAssignment, SimClass
from app.modules.campus_sim.seed_data import DEMO_EMAILS, seed_v11_demo
from app.modules.personal.admin_router import admin_personal_router
from app.modules.personal.demo_router import demo_router
from app.modules.personal.student_router import student_router
from app.modules.personal.teacher_router import teacher_router
from tests.conftest import TEST_TENANT_CODE, Tenant, admin_headers, login_headers

pytestmark = pytest.mark.anyio

DEMO_PASSWORD = "Demo@12345"

# (探针路径, router)：探针已存在说明 T6 已装配，跳过以免重复注册
_ROUTER_PROBES = (
    ("/api/v1/student/schedule", student_router),
    ("/api/v1/teacher/schedule", teacher_router),
    ("/api/v1/admin/personal-tasks/reconcile", admin_personal_router),
    ("/api/v1/admin/demo-env/reset", demo_router),
)


def _assert_new_routes_mounted() -> None:
    """T6 已在 main.py 末尾装配 4 类路由：只断言存在，不再重复 include（避免 Duplicate Operation ID）。"""
    paths = set(app.openapi().get("paths", {}))
    missing = [probe for probe, _router in _ROUTER_PROBES if probe not in paths]
    assert not missing, f"main.py 未装配以下 P0-07 路由：{missing}"


_assert_new_routes_mounted()


async def _demo_headers(client, email: str) -> dict:
    return await login_headers(client, email, password=DEMO_PASSWORD)


async def _seed_env(db_session) -> dict:
    """seed 演示数据并返回用例需要的稳定标识（全部为标量，避免 ORM 过期访问）。"""
    await db_session.rollback()
    tenant_id = (
        await db_session.execute(select(Tenant).where(Tenant.code == TEST_TENANT_CODE))
    ).scalar_one().id
    counts = await seed_v11_demo(db_session, tenant_id=tenant_id)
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
        "counts": counts,
        "user_ids": user_ids,
        "class_ids": class_ids,
        "assignment_ids": assignment_ids,
    }


async def _create_draft(
    client,
    headers,
    *,
    action_type: str,
    payload: dict,
    task_category: str,
    title: str,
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


async def _count(db_session, model, *conditions) -> int:
    await db_session.rollback()
    return (
        await db_session.execute(select(func.count()).select_from(model).where(*conditions))
    ).scalar_one()



async def test_student_reads_only_own_academic_data(client, db_session):
    ctx = await _seed_env(db_session)
    headers = await _demo_headers(client, "student1@ynufe.edu.cn")

    schedule = await client.get("/api/v1/student/schedule", headers=headers)
    assert schedule.status_code == 200, schedule.text
    codes = {row["course_code"] for row in schedule.json()["data"]}
    assert codes == {"SIM-CS201", "SIM-CS202", "SIM-GE101", "SIM-GE102"}
    assert all(row["is_mock_data"] for row in schedule.json()["data"])

    # 跨用户无入口：注入 student4 的 id 不改变结果，AI 课程不出现
    injected = await client.get(
        "/api/v1/student/schedule",
        params={"student_id": str(ctx["user_ids"]["student4@ynufe.edu.cn"])},
        headers=headers,
    )
    assert injected.status_code == 200, injected.text
    assert injected.json()["data"] == schedule.json()["data"]
    assert "SIM-AI201" not in {row["course_code"] for row in injected.json()["data"]}

    exams = await client.get("/api/v1/student/exams", headers=headers)
    assert exams.status_code == 200, exams.text
    assert {row["course_code"] for row in exams.json()["data"]} == {"SIM-CS201", "SIM-CS202"}

    grades = await client.get("/api/v1/student/grades", headers=headers)
    assert grades.status_code == 200, grades.text
    assert {row["course_code"] for row in grades.json()["data"]} == codes

    eligibility = await client.get("/api/v1/student/scholarships/eligibility", headers=headers)
    assert eligibility.status_code == 200, eligibility.text
    data = eligibility.json()["data"]
    assert "eligible" in data and "reasons" in data

    teacher_headers = await _demo_headers(client, "teacher1@ynufe.edu.cn")
    forbidden = await client.get("/api/v1/student/schedule", headers=teacher_headers)
    assert forbidden.status_code == 403, forbidden.text
    assert forbidden.json()["code"] == "FORBIDDEN"


async def test_teacher_reads_only_own_classes_and_notifications(client, db_session):
    ctx = await _seed_env(db_session)
    t1 = await _demo_headers(client, "teacher1@ynufe.edu.cn")
    t2 = await _demo_headers(client, "teacher2@ynufe.edu.cn")

    schedule = await client.get("/api/v1/teacher/schedule", headers=t1)
    assert schedule.status_code == 200, schedule.text
    assert {row["course_code"] for row in schedule.json()["data"]} == {
        "SIM-CS201",
        "SIM-CS202",
    }

    classes = await client.get("/api/v1/teacher/classes", headers=t1)
    assert classes.status_code == 200, classes.text
    rows = classes.json()["data"]
    assert [row["class_code"] for row in rows] == ["SIM-2024-CS-01"]
    assert rows[0]["student_count"] == 3

    t2_classes = await client.get("/api/v1/teacher/classes", headers=t2)
    assert [row["class_code"] for row in t2_classes.json()["data"]] == ["SIM-2024-AI-01"]

    # seed 无通知；他教师的通知不进入本人列表
    before = await client.get("/api/v1/teacher/notifications", headers=t1)
    assert before.status_code == 200, before.text
    assert before.json()["data"]["total"] == 0

    db_session.add(
        BusinessNotification(
            tenant_id=ctx["tenant_id"],
            sender_id=ctx["user_ids"]["teacher2@ynufe.edu.cn"],
            notice_type="CLASS_NOTICE",
            title="他教师通知",
            content="不应被 teacher1 看到",
            recipient_user_ids=[],
            recipient_count=0,
            status="published",
            published_at=datetime.now(tz=timezone.utc),
        )
    )
    await db_session.commit()

    after = await client.get("/api/v1/teacher/notifications", headers=t1)
    assert after.json()["data"]["total"] == 0
    t2_list = await client.get("/api/v1/teacher/notifications", headers=t2)
    assert t2_list.json()["data"]["total"] == 1


async def test_thin_forward_missing_task_id_or_nonce_returns_409(client, db_session):
    await _seed_env(db_session)
    student = await _demo_headers(client, "student1@ynufe.edu.cn")
    teacher = await _demo_headers(client, "teacher1@ynufe.edu.cn")

    for path in (
        "/api/v1/student/study-plans/confirm",
        "/api/v1/student/repair-orders",
    ):
        empty = await client.post(path, json={}, headers=student)
        assert empty.status_code == 409, (path, empty.text)
        assert empty.json()["code"] == "CONFIRMATION_REQUIRED"

        no_nonce = await client.post(
            path, json={"task_id": str(uuid.uuid4())}, headers=student
        )
        assert no_nonce.status_code == 409, (path, no_nonce.text)
        assert no_nonce.json()["code"] == "CONFIRMATION_REQUIRED"

    empty_notice = await client.post("/api/v1/teacher/notifications", json={}, headers=teacher)
    assert empty_notice.status_code == 409, empty_notice.text
    assert empty_notice.json()["code"] == "CONFIRMATION_REQUIRED"

    no_nonce_notice = await client.post(
        "/api/v1/teacher/notifications",
        json={"task_id": str(uuid.uuid4())},
        headers=teacher,
    )
    assert no_nonce_notice.status_code == 409
    assert no_nonce_notice.json()["code"] == "CONFIRMATION_REQUIRED"


async def test_student_cannot_use_teacher_endpoints(client, db_session):
    await _seed_env(db_session)
    student = await _demo_headers(client, "student1@ynufe.edu.cn")

    publish = await client.post("/api/v1/teacher/notifications", json={}, headers=student)
    assert publish.status_code == 403, publish.text
    assert publish.json()["code"] == "FORBIDDEN"

    schedule = await client.get("/api/v1/teacher/schedule", headers=student)
    assert schedule.status_code == 403


async def test_assignment_reminder_preflight_404_403_then_409(client, db_session):
    ctx = await _seed_env(db_session)
    teacher1 = await _demo_headers(client, "teacher1@ynufe.edu.cn")
    cs_assignment = ctx["assignment_ids"]["课程设计一：线性表应用"]
    ai_assignment = ctx["assignment_ids"]["实验报告：分类模型对比"]

    missing = await client.post(
        f"/api/v1/teacher/assignments/{uuid.uuid4()}/reminders", json={}, headers=teacher1
    )
    assert missing.status_code == 404, missing.text
    assert missing.json()["code"] == "NOT_FOUND"

    not_owner = await client.post(
        f"/api/v1/teacher/assignments/{ai_assignment}/reminders", json={}, headers=teacher1
    )
    assert not_owner.status_code == 403, not_owner.text
    assert not_owner.json()["code"] == "FORBIDDEN"

    no_task = await client.post(
        f"/api/v1/teacher/assignments/{cs_assignment}/reminders", json={}, headers=teacher1
    )
    assert no_task.status_code == 409, no_task.text
    assert no_task.json()["code"] == "CONFIRMATION_REQUIRED"


async def test_reminder_action_aligned_to_publish_class_notice(client, db_session):
    """催交端点对齐已注册动作 publish_class_notice+ASSIGNMENT_REMINDER，正常确认落地。"""
    ctx = await _seed_env(db_session)
    teacher1 = await _demo_headers(client, "teacher1@ynufe.edu.cn")
    cs_assignment = ctx["assignment_ids"]["课程设计一：线性表应用"]

    draft = await _create_draft(
        client,
        teacher1,
        action_type="publish_class_notice",
        payload={
            "notice_type": "ASSIGNMENT_REMINDER",
            "assignment_id": str(cs_assignment),
            "title": "《课程设计一》提交提醒",
            "notice_content": "请尚未提交的同学尽快补交。",
        },
        task_category="NOTICE",
        title="作业提交提醒",
    )

    before = await _count(db_session, BusinessNotification)
    resp = await client.post(
        f"/api/v1/teacher/assignments/{cs_assignment}/reminders",
        json={"task_id": draft["id"], "confirmation_nonce": draft["confirmation"]["nonce"]},
        headers=teacher1,
    )
    assert resp.status_code == 200, resp.text
    assert "未在工具注册表登记" not in resp.text
    assert resp.json()["data"]["status"] == "completed"

    await db_session.rollback()
    task = (
        await db_session.execute(
            select(PersonalTask)
            .where(PersonalTask.id == uuid.UUID(draft["id"]))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert task.status == "completed"
    assert await _count(db_session, BusinessNotification) == before + 1


async def test_cross_user_task_resource_is_404(client, db_session):
    await _seed_env(db_session)
    student1 = await _demo_headers(client, "student1@ynufe.edu.cn")
    student2 = await _demo_headers(client, "student2@ynufe.edu.cn")

    draft = await _create_draft(
        client,
        student1,
        action_type="create_study_plan",
        payload={
            "title": "本人学习计划",
            "plan_items": [
                {
                    "description": "数据结构复习",
                    "start_at": "2027-01-02T19:00:00+08:00",
                    "end_at": "2027-01-02T21:00:00+08:00",
                }
            ],
        },
        task_category="STUDY_PLAN",
        title="本人学习计划",
    )

    detail = await client.get(f"/api/v1/personal/tasks/{draft['id']}", headers=student2)
    assert detail.status_code == 404, detail.text
    assert detail.json()["code"] == "NOT_FOUND"

    confirm = await client.post(
        f"/api/v1/personal/tasks/{draft['id']}/confirm",
        json={"confirmation_nonce": draft["confirmation"]["nonce"]},
        headers=student2,
    )
    assert confirm.status_code == 404, confirm.text


async def test_admin_profile_patch_success_and_404(client, db_session):
    ctx = await _seed_env(db_session)
    _, admin = await admin_headers(db_session)
    student1_id = ctx["user_ids"]["student1@ynufe.edu.cn"]

    updated = await client.patch(
        f"/api/v1/admin/personal-profiles/{student1_id}",
        json={"phone_mock": "13800009999"},
        headers=admin,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["phone_mock"] == "13800009999"

    missing = await client.patch(
        f"/api/v1/admin/personal-profiles/{uuid.uuid4()}",
        json={"phone_mock": "13800000000"},
        headers=admin,
    )
    assert missing.status_code == 404, missing.text
    assert missing.json()["code"] == "NOT_FOUND"

    student = await _demo_headers(client, "student1@ynufe.edu.cn")
    forbidden = await client.patch(
        f"/api/v1/admin/personal-profiles/{student1_id}",
        json={"phone_mock": "13800001111"},
        headers=student,
    )
    assert forbidden.status_code == 403, forbidden.text


async def test_admin_reconcile_reaps_stale_task_idempotently(client, db_session):
    ctx = await _seed_env(db_session)
    _, admin = await admin_headers(db_session)

    first = await client.post("/api/v1/admin/personal-tasks/reconcile", json={}, headers=admin)
    assert first.status_code == 200, first.text
    assert first.json()["data"] == {"reaped": 0, "threshold_seconds": 300}

    stale = PersonalTask(
        tenant_id=ctx["tenant_id"],
        user_id=ctx["user_ids"]["student1@ynufe.edu.cn"],
        source_type="AGENT",
        task_category="TODO",
        title="长时间未结束的任务",
        status="running",
        priority="MEDIUM",
        updated_at=datetime.now(tz=timezone.utc) - timedelta(seconds=900),
    )
    db_session.add(stale)
    await db_session.commit()

    second = await client.post(
        "/api/v1/admin/personal-tasks/reconcile",
        json={"threshold_seconds": 300},
        headers=admin,
    )
    assert second.status_code == 200, second.text
    assert second.json()["data"] == {"reaped": 1, "threshold_seconds": 300}

    third = await client.post(
        "/api/v1/admin/personal-tasks/reconcile",
        json={"threshold_seconds": 300},
        headers=admin,
    )
    assert third.json()["data"]["reaped"] == 0

    await db_session.rollback()
    reaped = (
        await db_session.execute(
            select(PersonalTask)
            .where(PersonalTask.id == stale.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert reaped.status == "failed"