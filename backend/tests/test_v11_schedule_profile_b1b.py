"""Batch 1B · P1-06 日程枚举归一 + P1-07 注册建档与懒初始化。

- P1-06：历史 seed/旧写入的 ``study_plan``/``exam_review``/``teaching`` 等取值在
  Schema 校验前归一为规范大写枚举，存量行经迁移/服务清洗后全库 PATCH 均 200。
- P1-07：注册与管理端建号即建档；GET 档案对缺失账号幂等懒初始化，不再恒 404。
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.models import PersonalProfile, PersonalSchedule, User
from app.modules.personal.schedule_service import (
    SCHEDULE_TYPE_ALIASES,
    ScheduleIn,
    ScheduleUpdate,
    normalize_schedule_type,
    normalize_stored_schedule_types,
)
from tests.conftest import admin_headers, insert_user, login_headers, register_user

pytestmark = pytest.mark.anyio


def _window() -> tuple[datetime, datetime]:
    base = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return base, base + timedelta(hours=24)


def test_alias_mapping_normalizes_to_canonical_uppercase():
    expected = {
        "study_plan": "STUDY",
        "exam_review": "STUDY",
        "review": "STUDY",
        "teaching": "TEACHING",
        "course": "TEACHING",
        "meeting": "MEETING",
        "reminder": "REMINDER",
        "other": "OTHER",
        "STUDY": "STUDY",
        "  Teaching  ": "TEACHING",
    }
    for raw, canonical in expected.items():
        assert normalize_schedule_type(raw) == canonical
    assert SCHEDULE_TYPE_ALIASES["STUDY_PLAN"] == "STUDY"
    assert SCHEDULE_TYPE_ALIASES["EXAM_REVIEW"] == "STUDY"
    # 未知值原样返回（大写化），由 Literal 报 422；None 不参与归一
    assert normalize_schedule_type("vacation") == "VACATION"
    assert normalize_schedule_type(None) is None


def test_schemas_normalize_before_literal_validation():
    start, end = _window()
    created = ScheduleIn(
        schedule_type="study_plan", title="复习", start_at=start, end_at=end
    )
    assert created.schedule_type == "STUDY"
    assert ScheduleUpdate(schedule_type="exam_review").schedule_type == "STUDY"
    assert ScheduleUpdate(schedule_type=" teaching ").schedule_type == "TEACHING"
    with pytest.raises(ValidationError):
        ScheduleUpdate(schedule_type="vacation")


async def test_normalize_stored_types_is_idempotent(db_session):
    user = await insert_user(db_session, email=f"clean-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT")
    start, end = _window()
    legacy_types = ("study_plan", "exam_review", "teaching", "STUDY")
    db_session.add_all(
        [
            PersonalSchedule(
                tenant_id=user.tenant_id,
                user_id=user.id,
                schedule_type=value,
                title=f"存量-{value}",
                start_at=start + timedelta(hours=index * 2),
                end_at=end + timedelta(hours=index * 2),
                status="active",
            )
            for index, value in enumerate(legacy_types)
        ]
    )
    await db_session.commit()

    updated = await normalize_stored_schedule_types(db_session)
    assert updated == 3
    rows = (
        await db_session.execute(
            select(PersonalSchedule).where(PersonalSchedule.user_id == user.id)
        )
    ).scalars().all()
    assert {row.schedule_type for row in rows} == {"STUDY", "TEACHING"}
    assert await normalize_stored_schedule_types(db_session) == 0


async def test_every_stored_schedule_patch_returns_200(client, db_session):
    email = "b1b-schedule@test.edu"
    await register_user(client, email)
    headers = await login_headers(client, email)
    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()

    start, _ = _window()
    created = await client.post(
        "/api/v1/personal/schedules",
        json={
            "schedule_type": "STUDY",
            "title": "新建日程",
            "start_at": start.isoformat(),
            "end_at": (start + timedelta(hours=1)).isoformat(),
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text

    db_session.add_all(
        [
            PersonalSchedule(
                tenant_id=user.tenant_id,
                user_id=user.id,
                schedule_type="study_plan",
                title="存量学习计划",
                start_at=start + timedelta(hours=2),
                end_at=start + timedelta(hours=3),
                status="active",
            ),
            PersonalSchedule(
                tenant_id=user.tenant_id,
                user_id=user.id,
                schedule_type="exam_review",
                title="存量复习",
                start_at=start + timedelta(hours=4),
                end_at=start + timedelta(hours=5),
                status="active",
            ),
        ]
    )
    await db_session.commit()

    window_end = start + timedelta(hours=6)
    listed = await client.get(
        "/api/v1/personal/schedules",
        params={"start_at": (start - timedelta(hours=1)).isoformat(), "end_at": window_end.isoformat()},
        headers=headers,
    )
    assert listed.status_code == 200, listed.text
    schedules = listed.json()["data"]["schedules"]
    assert len(schedules) == 3
    assert {item["schedule_type"] for item in schedules} == {"STUDY"}

    # 全库逐条以历史取值 PATCH（回归点：归一前会 400）
    for item in schedules:
        patched = await client.patch(
            f"/api/v1/personal/schedules/{item['id']}",
            json={"schedule_type": "study_plan", "title": f"编辑-{item['id'][:8]}"},
            headers=headers,
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["data"]["schedule_type"] == "STUDY"

    legacy_patch = await client.patch(
        f"/api/v1/personal/schedules/{schedules[0]['id']}",
        json={"schedule_type": "exam_review"},
        headers=headers,
    )
    assert legacy_patch.status_code == 200, legacy_patch.text
    assert legacy_patch.json()["data"]["schedule_type"] == "STUDY"

    invalid = await client.patch(
        f"/api/v1/personal/schedules/{schedules[0]['id']}",
        json={"schedule_type": "vacation"},
        headers=headers,
    )
    assert invalid.status_code == 400, invalid.text


async def test_register_creates_profile_and_get_is_200(client, db_session):
    email = "b1b-register@test.edu"
    await register_user(
        client,
        email,
        display_name="新注册同学",
        extra={"campus_id_no": "20260001", "department": "会计学院"},
    )
    headers = await login_headers(client, email)

    resp = await client.get("/api/v1/personal/profile", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["profile_type"] == "STUDENT"
    assert data["full_name"] == "新注册同学"
    assert data["student_or_staff_no"] == "20260001"
    assert data["college"] == "会计学院"
    assert data["is_mock_data"] is False

    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
    count = await db_session.scalar(
        select(func.count())
        .select_from(PersonalProfile)
        .where(PersonalProfile.user_id == user.id)
    )
    assert count == 1


async def test_get_profile_lazily_initializes_missing_profile(client, db_session):
    email = "b1b-lazy@test.edu"
    await insert_user(db_session, email=email, role="STUDENT")
    headers = await login_headers(client, email)

    first = await client.get("/api/v1/personal/profile", headers=headers)
    assert first.status_code == 200, first.text
    second = await client.get("/api/v1/personal/profile", headers=headers)
    assert second.status_code == 200, second.text
    assert first.json()["data"]["id"] == second.json()["data"]["id"]

    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
    count = await db_session.scalar(
        select(func.count())
        .select_from(PersonalProfile)
        .where(PersonalProfile.user_id == user.id)
    )
    assert count == 1

    patched = await client.patch(
        "/api/v1/personal/profile", json={"bio": "懒初始化后可写"}, headers=headers
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["bio"] == "懒初始化后可写"


async def test_admin_created_user_gets_profile(client, db_session):
    _, admin = await admin_headers(db_session)
    email = "b1b-admin-made@test.edu"
    created = await client.post(
        "/api/v1/admin/users",
        json={
            "email": email,
            "password": "Passw0rd123",
            "display_name": "新建教师",
            "role": "TEACHER",
            "campus_id_no": "T2026001",
            "department": "信息学院",
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    user_id = uuid.UUID(created.json()["data"]["id"])

    profile = (
        await db_session.execute(
            select(PersonalProfile).where(PersonalProfile.user_id == user_id)
        )
    ).scalar_one_or_none()
    assert profile is not None
    assert profile.profile_type == "TEACHER"
    assert profile.full_name == "新建教师"
    assert profile.student_or_staff_no == "T2026001"
    assert profile.college == "信息学院"
    assert profile.is_mock_data is False