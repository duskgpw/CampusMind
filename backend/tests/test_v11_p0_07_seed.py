"""V1.1 P0-07 演示种子契约测试（C-SEED@1 / C-AGENT-SEED@1 / B-08）。

覆盖 design.md §1.2：
- 首跑各类行数与固定标号、`is_mock_data=true` 口径；
- 复跑按自然键 upsert 行数不变；
- `force=true` 清理演示行后回到基线，真实用户与真实数据不受影响；
- 8 个演示账号可登录（Argon2id `verify_password`），同名已有账号不改密码；
- B-08：seed 后 6 个 `agent_key` 在 `agent_registry` 存在，`resolve_skill(..., session=...)`
  命中且 DB 行值（duty_prompt/tool_whitelist/allowed_roles）生效。
"""

import uuid

import pytest
from sqlalchemy import func, select

from app.core.security import verify_password
from app.models import (
    AgentRegistry,
    BusinessAssignment,
    BusinessAssignmentSubmission,
    PersonalProfile,
    PersonalSchedule,
    SimClass,
    SimCourse,
    SimCourseEnrollment,
    SimExam,
    SimGrade,
    Tenant,
    User,
)
from app.modules.campus_sim.seed_data import DEMO_EMAILS, seed_v11_demo
from app.modules.chat.agents.registry import resolve_skill
from app.modules.chat.skills.configurable import ConfigurableToolSkill
from tests.conftest import TEST_PASSWORD, TEST_TENANT_CODE, register_user

pytestmark = pytest.mark.anyio

DEMO_PASSWORD = "Demo@12345"

AGENT_KEYS = (
    "personal_assistant",
    "student_agent",
    "teacher_agent",
    "knowledge_agent",
    "task_planning",
    "business_execution",
)

# C-AGENT-SEED@1：allowed_roles 修正版
EXPECTED_ROLES = {
    "personal_assistant": ("STUDENT", "TEACHER", "ADMIN"),
    "student_agent": ("STUDENT",),
    "teacher_agent": ("TEACHER",),
    "knowledge_agent": ("STUDENT", "TEACHER", "ADMIN"),
    "task_planning": ("STUDENT", "TEACHER"),
    "business_execution": ("STUDENT", "TEACHER"),
}

# 首跑基线（REQ-SEED-01/02 口径）
BASELINE_COUNTS = {
    "users": 8,
    "students": 5,
    "teachers": 3,
    "profiles": 8,
    "classes": 2,
    "courses": 6,
    "exams": 3,
    "assignments": 2,
    "submissions": 5,
    "schedules": 9,
    "agents": 6,
}


async def _tenant_id(db_session) -> uuid.UUID:
    tenant = (
        await db_session.execute(select(Tenant).where(Tenant.code == TEST_TENANT_CODE))
    ).scalar_one()
    return tenant.id


async def _count(session, model, *conditions) -> int:
    return (
        await session.execute(select(func.count()).select_from(model).where(*conditions))
    ).scalar_one()


async def _snapshot(session, tenant_id: uuid.UUID) -> dict[str, int]:
    """演示数据行数快照（用于复跑/force 前后对比）。"""
    await session.rollback()
    return {
        "users": await _count(session, User, User.email.in_(DEMO_EMAILS)),
        "agents": await _count(session, AgentRegistry, AgentRegistry.tenant_id == tenant_id),
        "classes": await _count(session, SimClass, SimClass.tenant_id == tenant_id),
        "courses": await _count(session, SimCourse, SimCourse.tenant_id == tenant_id),
        "enrollments": await _count(
            session, SimCourseEnrollment, SimCourseEnrollment.tenant_id == tenant_id
        ),
        "grades": await _count(session, SimGrade, SimGrade.tenant_id == tenant_id),
        "exams": await _count(session, SimExam, SimExam.tenant_id == tenant_id),
        # 演示行口径：force 只清理 is_mock_data=true，真实作业/提交会保留
        "assignments": await _count(
            session,
            BusinessAssignment,
            BusinessAssignment.tenant_id == tenant_id,
            BusinessAssignment.is_mock_data.is_(True),
        ),
        "submissions": await _count(
            session,
            BusinessAssignmentSubmission,
            BusinessAssignmentSubmission.tenant_id == tenant_id,
            BusinessAssignmentSubmission.is_mock_data.is_(True),
        ),
        "profiles": await _count(session, PersonalProfile, PersonalProfile.tenant_id == tenant_id),
        "schedules": await _count(
            session, PersonalSchedule, PersonalSchedule.tenant_id == tenant_id
        ),
    }


async def test_seed_first_run_counts_staff_numbers_and_mock_flags(db_session):
    tenant_id = await _tenant_id(db_session)
    counts = await seed_v11_demo(db_session, tenant_id=tenant_id)

    for key, expected in BASELINE_COUNTS.items():
        assert counts[key] == expected, (key, counts)
    assert counts["enrollments"] == 20
    assert counts["grades"] == 20

    snapshot = await _snapshot(db_session, tenant_id)
    assert snapshot == {
        "users": 8,
        "agents": 6,
        "classes": 2,
        "courses": 6,
        "enrollments": 20,
        "grades": 20,
        "exams": 3,
        "assignments": 2,
        "submissions": 5,
        "profiles": 8,
        "schedules": 9,
    }

    # REQ-SEED-04：演示行全部 is_mock_data=true（PersonalSchedule 无该列，按数量断言）
    for model in (
        SimClass,
        SimCourse,
        SimCourseEnrollment,
        SimGrade,
        SimExam,
        BusinessAssignment,
        BusinessAssignmentSubmission,
        PersonalProfile,
    ):
        total = await _count(db_session, model, model.tenant_id == tenant_id)
        mocked = await _count(
            db_session, model, model.tenant_id == tenant_id, model.is_mock_data.is_(True)
        )
        assert total == mocked > 0, (model.__name__, total, mocked)

    # 固定学号/工号
    profiles = (
        await db_session.execute(
            select(PersonalProfile).where(PersonalProfile.tenant_id == tenant_id)
        )
    ).scalars().all()
    student_numbers = {
        row.student_or_staff_no for row in profiles if row.profile_type == "STUDENT"
    }
    teacher_numbers = {
        row.student_or_staff_no for row in profiles if row.profile_type == "TEACHER"
    }
    assert student_numbers == {f"SIM-S{i:03d}" for i in range(1, 6)}
    assert teacher_numbers == {f"SIM-T{i:03d}" for i in range(1, 4)}

    cs_class = (
        await db_session.execute(
            select(SimClass).where(SimClass.class_code == "SIM-2024-CS-01")
        )
    ).scalar_one()
    cs_students = {row.student_or_staff_no for row in profiles if row.class_id == cs_class.id}
    assert cs_students == {"SIM-S001", "SIM-S002", "SIM-S003"}

    users = (
        await db_session.execute(select(User).where(User.email.in_(DEMO_EMAILS)))
    ).scalars().all()
    assert {row.role for row in users if row.email.startswith("student")} == {"STUDENT"}
    assert {row.role for row in users if row.email.startswith("teacher")} == {"TEACHER"}
    assert all(row.status == "ACTIVE" for row in users)


async def test_seed_rerun_is_idempotent(db_session):
    tenant_id = await _tenant_id(db_session)
    first_counts = await seed_v11_demo(db_session, tenant_id=tenant_id)
    first_snapshot = await _snapshot(db_session, tenant_id)

    second_counts = await seed_v11_demo(db_session, tenant_id=tenant_id)
    second_snapshot = await _snapshot(db_session, tenant_id)

    assert second_counts == first_counts
    assert second_snapshot == first_snapshot

    # 无重复行：班级/课程/考试/作业/提交/Agent 的自然键唯一
    class_codes = (
        await db_session.execute(
            select(SimClass.class_code).where(SimClass.tenant_id == tenant_id)
        )
    ).scalars().all()
    assert sorted(class_codes) == ["SIM-2024-AI-01", "SIM-2024-CS-01"]

    agent_keys = (
        await db_session.execute(
            select(AgentRegistry.agent_key).where(AgentRegistry.tenant_id == tenant_id)
        )
    ).scalars().all()
    assert sorted(agent_keys) == sorted(AGENT_KEYS)


async def test_seed_force_returns_to_baseline_and_keeps_real_rows(client, db_session):
    tenant_id = await _tenant_id(db_session)
    baseline_counts = await seed_v11_demo(db_session, tenant_id=tenant_id)
    baseline_snapshot = await _snapshot(db_session, tenant_id)

    # 真实用户 + 真实作业（is_mock_data=false）不被 force 清理
    await register_user(client, "real-teacher@test.edu")
    await db_session.rollback()
    real_user = (
        await db_session.execute(select(User).where(User.email == "real-teacher@test.edu"))
    ).scalar_one()
    real_assignment = BusinessAssignment(
        tenant_id=tenant_id,
        teacher_id=real_user.id,
        title="真实作业（非演示）",
        status="open",
        is_mock_data=False,
    )
    db_session.add(real_assignment)
    await db_session.commit()

    forced_counts = await seed_v11_demo(db_session, tenant_id=tenant_id, force=True)
    assert forced_counts == baseline_counts
    snapshot = await _snapshot(db_session, tenant_id)
    assert {key: value for key, value in snapshot.items() if key != "profiles"} == {
        key: value for key, value in baseline_snapshot.items() if key != "profiles"
    }
    # 注册即建档（P1-07）：真实用户的档案随注册创建，force 清理后仍保留
    assert snapshot["profiles"] == baseline_snapshot["profiles"] + 1

    await db_session.rollback()
    assert (
        await db_session.execute(select(User).where(User.email == "real-teacher@test.edu"))
    ).scalar_one_or_none() is not None
    assert (
        await db_session.execute(
            select(BusinessAssignment).where(
                BusinessAssignment.title == "真实作业（非演示）",
                BusinessAssignment.is_mock_data.is_(False),
            )
        )
    ).scalar_one_or_none() is not None
    # 演示行数回到基线（不翻倍）
    assert await _count(db_session, SimClass, SimClass.tenant_id == tenant_id) == 2
    assert await _count(
        db_session, AgentRegistry, AgentRegistry.tenant_id == tenant_id
    ) == 6


async def test_demo_accounts_can_login_and_verify_password(client, db_session):
    tenant_id = await _tenant_id(db_session)
    await seed_v11_demo(db_session, tenant_id=tenant_id)
    await db_session.rollback()

    users = (
        await db_session.execute(select(User).where(User.email.in_(DEMO_EMAILS)))
    ).scalars().all()
    assert len(users) == 8
    for user in users:
        assert user.password_hash, user.email
        assert verify_password(DEMO_PASSWORD, user.password_hash), user.email

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "student1@ynufe.edu.cn", "password": DEMO_PASSWORD},
    )
    assert login.status_code == 200, login.text
    assert login.json()["data"]["user"]["role"] == "STUDENT"

    teacher_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "teacher1@ynufe.edu.cn", "password": DEMO_PASSWORD},
    )
    assert teacher_login.status_code == 200, teacher_login.text
    assert teacher_login.json()["data"]["user"]["role"] == "TEACHER"


async def test_seed_reuses_existing_account_without_resetting_password(client, db_session):
    tenant_id = await _tenant_id(db_session)
    # 同名非演示账号（注册流程创建，无档案）→ seed 复用、不改密码
    await register_user(client, "student1@ynufe.edu.cn")
    await db_session.rollback()

    await seed_v11_demo(db_session, tenant_id=tenant_id)
    await db_session.rollback()

    user = (
        await db_session.execute(select(User).where(User.email == "student1@ynufe.edu.cn"))
    ).scalar_one()
    assert verify_password(TEST_PASSWORD, user.password_hash)
    assert not verify_password(DEMO_PASSWORD, user.password_hash)
    assert user.role == "STUDENT"

    profile = (
        await db_session.execute(
            select(PersonalProfile).where(PersonalProfile.user_id == user.id)
        )
    ).scalar_one()
    assert profile.is_mock_data is True
    assert profile.student_or_staff_no == "SIM-S001"

    counts = await _snapshot(db_session, tenant_id)
    assert counts["users"] == 8
    assert counts["profiles"] == 8


async def test_seeded_agents_resolve_skill_from_db(db_session):
    """B-08：6 个 agent_key 经 resolve_skill(session=...) 命中且 DB 值生效。"""
    tenant_id = await _tenant_id(db_session)
    await seed_v11_demo(db_session, tenant_id=tenant_id)
    await db_session.rollback()

    rows = {
        row.agent_key: row
        for row in (
            await db_session.execute(
                select(AgentRegistry).where(AgentRegistry.tenant_id == tenant_id)
            )
        ).scalars().all()
    }
    assert sorted(rows) == sorted(AGENT_KEYS)

    for key in AGENT_KEYS:
        row = rows[key]
        assert tuple(row.allowed_roles) == EXPECTED_ROLES[key], key
        assert row.tool_whitelist, key

        skill = await resolve_skill(key, session=db_session, tenant_id=str(tenant_id))
        assert skill is not None, key
        assert skill.skill_id == key
        assert isinstance(skill, ConfigurableToolSkill)
        assert skill.tool_whitelist == tuple(row.tool_whitelist)
        assert skill.display_name == row.display_name

    # DB 修改即时生效：resolve_skill 不得落回内置提示词
    marker = "DB 生效标记：教师专属职责-2026"
    rows["teacher_agent"].duty_prompt = marker
    await db_session.commit()

    skill = await resolve_skill("teacher_agent", session=db_session, tenant_id=str(tenant_id))
    assert skill is not None
    assert marker in skill.system_prompt()