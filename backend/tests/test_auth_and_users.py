"""认证与用户管理测试（R11）：注册防提权、禁用/角色变更即时吊销、RBAC 守卫、
末位管理员保护、管理员重置密码。"""


import pytest

from app.core.security import create_access_token
from tests.conftest import (
    TEST_PASSWORD,
    admin_headers,
    bearer,
    insert_user,
    login_headers,
    register_user,
)

pytestmark = pytest.mark.anyio


async def test_register_forces_student_role(client):
    data = await register_user(
        client, "privilege@test.edu", extra={"role": "ADMIN", "status": "DISABLED"}
    )
    assert data["user"]["role"] == "STUDENT"


async def test_register_duplicate_email_rejected(client):
    await register_user(client, "dup@test.edu")
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "dup@test.edu",
            "password": TEST_PASSWORD,
            "display_name": "重复注册",
        },
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "BAD_REQUEST"


async def test_register_weak_password_rejected(client):
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "weak@test.edu",
            "password": "123",
            "display_name": "弱密码",
        },
    )
    assert resp.status_code == 400


async def test_login_wrong_password_rejected(client):
    await register_user(client, "loginfail@test.edu")
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "loginfail@test.edu", "password": "TotallyWrong1"},
    )
    assert resp.status_code == 401


async def test_disabled_account_instant_revocation(client, db_session):
    user = await insert_user(db_session, email="victim@test.edu", role="STUDENT")
    victim_headers = bearer(
        create_access_token(
            user_id=str(user.id), role="STUDENT", tenant_id=str(user.tenant_id)
        )
    )
    _, admin_h = await admin_headers(db_session)

    resp = await client.patch(
        f"/api/v1/admin/users/{user.id}/status",
        json={"status": "DISABLED"},
        headers=admin_h,
    )
    assert resp.status_code == 200

    resp = await client.get("/api/v1/users/me", headers=victim_headers)
    assert resp.status_code == 401


async def test_role_change_revokes_sessions(client, db_session):
    user = await insert_user(db_session, email="rolechange@test.edu", role="STUDENT")
    old_headers = bearer(
        create_access_token(
            user_id=str(user.id), role="STUDENT", tenant_id=str(user.tenant_id)
        )
    )
    _, admin_h = await admin_headers(db_session)

    resp = await client.patch(
        f"/api/v1/admin/users/{user.id}/role",
        json={"role": "TEACHER"},
        headers=admin_h,
    )
    assert resp.status_code == 200

    resp = await client.get("/api/v1/users/me", headers=old_headers)
    assert resp.status_code == 401


async def test_non_admin_forbidden_on_admin_routes(client):
    await register_user(client, "student403@test.edu")
    headers = await login_headers(client, "student403@test.edu")
    resp = await client.get("/api/v1/admin/users", headers=headers)
    assert resp.status_code == 403
    assert resp.json()["code"] == "FORBIDDEN"


async def test_last_admin_cannot_self_demote(client, db_session):
    admin, admin_h = await admin_headers(db_session)
    resp = await client.patch(
        f"/api/v1/admin/users/{admin.id}/role",
        json={"role": "STUDENT"},
        headers=admin_h,
    )
    assert resp.status_code == 400


async def test_admin_user_list_search(client, db_session):
    _, admin_h = await admin_headers(db_session)
    await register_user(client, "searchme@test.edu", display_name="检索目标用户")
    resp = await client.get(
        "/api/v1/admin/users?keyword=searchme", headers=admin_h
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["total"] >= 1
    assert any(item["email"] == "searchme@test.edu" for item in data["items"])


async def test_admin_reset_password_returns_temporary(client, db_session):
    user = await insert_user(db_session, email="reset@test.edu", role="STUDENT")
    _, admin_h = await admin_headers(db_session)

    resp = await client.post(
        f"/api/v1/admin/users/{user.id}/reset-password", headers=admin_h
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    temp_passwords = [
        value
        for value in (data.values() if isinstance(data, dict) else [])
        if isinstance(value, str) and len(value) >= 8
    ]
    assert temp_passwords, "响应应包含一次性临时密码"

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "reset@test.edu", "password": temp_passwords[0]},
    )
    assert login.status_code == 200