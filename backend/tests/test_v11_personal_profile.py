"""V1.1 个人档案与受控记忆（T6 / C-PERSONAL-PROFILE@1）。

- REQ-PROF-01：PATCH 白名单（phone_mock / bio），关键字段 403（先于 422），其余字段 422。
- REQ-PROF-02：`build_authorized_context` 仅 active 偏好 + confirmed 记忆，上限 10 条。
"""

import uuid

import pytest
from sqlalchemy import select

from app.models import PersonalMemory, PersonalPreference, PersonalProfile, Tenant, User
from app.modules.personal.memory_service import PreferenceMemoryService, build_authorized_context
from tests.conftest import login_headers, register_user

pytestmark = pytest.mark.anyio

CRITICAL_FIELDS = {
    "student_or_staff_no": "20230001",
    "college": "会计学院",
    "major": "会计学",
    "grade": "2023",
    "class_id": str(uuid.uuid4()),
    "title": "讲师",
    "role": "TEACHER",
}


async def _student_with_profile(client, db_session, email: str) -> tuple[User, dict]:
    await register_user(client, email)
    headers = await login_headers(client, email)
    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
    tenant = (
        await db_session.execute(select(Tenant).where(Tenant.code == "ynufe"))
    ).scalar_one()
    profile = PersonalProfile(
        tenant_id=tenant.id,
        user_id=user.id,
        profile_type="STUDENT",
        full_name="测试学生",
        student_or_staff_no="20230099",
        college=None,
    )
    db_session.add(profile)
    await db_session.commit()
    return user, headers


async def test_get_profile_and_whitelisted_patch(client, db_session):
    user, headers = await _student_with_profile(client, db_session, "v11-prof@test.edu")

    resp = await client.get("/api/v1/personal/profile", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["user_id"] == str(user.id)
    assert data["email"] == "v11-prof@test.edu"

    patched = await client.patch(
        "/api/v1/personal/profile",
        json={"phone_mock": "13800001111", "bio": "本人简介"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["phone_mock"] == "13800001111"
    assert patched.json()["data"]["bio"] == "本人简介"

    await db_session.rollback()
    profile = (
        await db_session.execute(
            select(PersonalProfile).where(PersonalProfile.user_id == user.id)
        )
    ).scalar_one()
    assert profile.phone_mock == "13800001111"
    assert profile.bio == "本人简介"


async def test_patch_critical_fields_forbidden_and_not_written(client, db_session):
    user, headers = await _student_with_profile(client, db_session, "v11-prof-403@test.edu")

    for field, value in CRITICAL_FIELDS.items():
        resp = await client.patch(
            "/api/v1/personal/profile", json={field: value}, headers=headers
        )
        assert resp.status_code == 403, f"{field}: {resp.text}"
        assert resp.json()["code"] == "FORBIDDEN"

    # 关键字段 + 白名单外字段同时出现时，关键字段 403 优先（B-06 判定顺序）
    mixed = await client.patch(
        "/api/v1/personal/profile",
        json={"college": "金融学院", "email": "hacked@test.edu"},
        headers=headers,
    )
    assert mixed.status_code == 403
    assert mixed.json()["code"] == "FORBIDDEN"

    await db_session.rollback()
    profile = (
        await db_session.execute(
            select(PersonalProfile).where(PersonalProfile.user_id == user.id)
        )
    ).scalar_one()
    assert profile.college is None
    assert profile.student_or_staff_no == "20230099"
    refreshed_user = (
        await db_session.execute(select(User).where(User.id == user.id))
    ).scalar_one()
    assert refreshed_user.email == "v11-prof-403@test.edu"


async def test_patch_non_whitelisted_field_422(client, db_session):
    _, headers = await _student_with_profile(client, db_session, "v11-prof-422@test.edu")

    resp = await client.patch(
        "/api/v1/personal/profile",
        json={"email": "new@test.edu"},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "VALIDATION_ERROR"

    empty = await client.patch("/api/v1/personal/profile", json={}, headers=headers)
    assert empty.status_code == 422


async def test_build_authorized_context_limits_to_10_and_filters(db_session):

    # 直接构造用户（不经 HTTP），避免上下文用例依赖额外请求
    tenant = (
        await db_session.execute(select(Tenant).where(Tenant.code == "ynufe"))
    ).scalar_one()
    from tests.conftest import insert_user

    user = await insert_user(
        db_session, email=f"v11-ctx-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )

    inactive_ids: set[uuid.UUID] = set()
    active_ids: set[uuid.UUID] = set()
    active_prefs: list[PersonalPreference] = []
    inactive_prefs: list[PersonalPreference] = []
    for index in range(15):
        pref = PersonalPreference(
            tenant_id=tenant.id,
            user_id=user.id,
            pref_category="STUDY",
            pref_key=f"key-{index}",
            pref_value={"value": index},
            is_active=True,
        )
        db_session.add(pref)
        active_prefs.append(pref)
    for index in range(3):
        pref = PersonalPreference(
            tenant_id=tenant.id,
            user_id=user.id,
            pref_category="STUDY",
            pref_key=f"inactive-{index}",
            pref_value={"value": index},
            is_active=False,
        )
        db_session.add(pref)
        inactive_prefs.append(pref)

    confirmed_ids: set[uuid.UUID] = set()
    unconfirmed_ids: set[uuid.UUID] = set()
    confirmed_memories: list[PersonalMemory] = []
    unconfirmed_memories: list[PersonalMemory] = []
    for index in range(15):
        memory = PersonalMemory(
            tenant_id=tenant.id,
            user_id=user.id,
            memory_type="FACT",
            memory_source="USER_EXPLICIT",
            content=f"已确认记忆-{index}",
            is_confirmed=True,
        )
        db_session.add(memory)
        confirmed_memories.append(memory)
    for index in range(3):
        memory = PersonalMemory(
            tenant_id=tenant.id,
            user_id=user.id,
            memory_type="INFERENCE",
            memory_source="AI_INFERRED",
            content=f"未确认推断-{index}",
            is_confirmed=False,
        )
        db_session.add(memory)
        unconfirmed_memories.append(memory)
    await db_session.flush()  # 先 flush 取得主键，再在 commit 过期前收集集合
    active_ids = {pref.id for pref in active_prefs}
    inactive_ids = {pref.id for pref in inactive_prefs}
    confirmed_ids = {memory.id for memory in confirmed_memories}
    unconfirmed_ids = {memory.id for memory in unconfirmed_memories}
    await db_session.commit()

    context = await build_authorized_context(db_session, user, limit=10)
    assert context.total == 10
    assert len(context.entries) == 10
    assert len(context.preferences) + len(context.memories) == 10

    entry_ids = {entry.id for entry in context.entries}
    assert entry_ids.isdisjoint(inactive_ids)
    assert entry_ids.isdisjoint(unconfirmed_ids)
    assert entry_ids.issubset(active_ids | confirmed_ids)
    assert {entry.kind for entry in context.entries} <= {"preference", "memory"}

    empty = await PreferenceMemoryService(db_session, user).build_authorized_context(limit=0)
    assert empty.total == 0 and empty.entries == []


async def test_authorized_context_is_isolated_per_user(db_session):
    tenant = (
        await db_session.execute(select(Tenant).where(Tenant.code == "ynufe"))
    ).scalar_one()
    from tests.conftest import insert_user

    user_a = await insert_user(
        db_session, email=f"v11-ctx-a-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )
    user_b = await insert_user(
        db_session, email=f"v11-ctx-b-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )
    memory_a = PersonalMemory(
        tenant_id=tenant.id,
        user_id=user_a.id,
        memory_type="FACT",
        memory_source="USER_EXPLICIT",
        content="A 的记忆",
        is_confirmed=True,
    )
    db_session.add(memory_a)
    await db_session.commit()

    context_b = await build_authorized_context(db_session, user_b, limit=10)
    assert context_b.total == 0
    assert context_b.entries == []