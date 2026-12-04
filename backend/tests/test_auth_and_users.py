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
    assert isinstance(data, dict) and isinstance(data.get("temp_password"), str)
    assert len(data["temp_password"]) >= 8

    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "reset@test.edu", "password": data["temp_password"]},
    )
    assert login.status_code == 200


async def test_role_change_and_reset_allow_relogin_while_revoking_old_token(client, db_session):
    user = await insert_user(db_session, email="relogin@test.edu", role="STUDENT")
    old_headers = await login_headers(client, "relogin@test.edu")
    _, admin_h = await admin_headers(db_session)

    # 1) 角色变更后：旧 token 立即 401，但重新登录后新 token 立即可用
    resp = await client.patch(
        f"/api/v1/admin/users/{user.id}/role",
        json={"role": "TEACHER"},
        headers=admin_h,
    )
    assert resp.status_code == 200
    assert (await client.get("/api/v1/users/me", headers=old_headers)).status_code == 401

    new_headers = await login_headers(client, "relogin@test.edu")
    me_resp = await client.get("/api/v1/users/me", headers=new_headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["data"]["role"] == "TEACHER"

    # 2) 管理员重置密码后：此前会话立即 401，用临时密码重新登录后立即可用
    reset_resp = await client.post(
        f"/api/v1/admin/users/{user.id}/reset-password", headers=admin_h
    )
    assert reset_resp.status_code == 200
    temp_pw = reset_resp.json()["data"]["temp_password"]
    assert (await client.get("/api/v1/users/me", headers=new_headers)).status_code == 401

    after_reset_headers = await login_headers(client, "relogin@test.edu", password=temp_pw)
    assert (await client.get("/api/v1/users/me", headers=after_reset_headers)).status_code == 200