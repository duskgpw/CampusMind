"""服务请求测试（R11）：唯一单号、跨用户隔离 403、指派流转闭环、resolution_note 强制。"""

import re

import pytest

from app.core.security import create_access_token
from tests.conftest import (
    admin_headers,
    bearer,
    insert_user,
    login_headers,
    register_user,
)

pytestmark = pytest.mark.anyio


async def _student_headers(client, email: str) -> dict:
    await register_user(client, email)
    return await login_headers(client, email)


async def _submit(client, headers, *, title="投影仪故障报修") -> dict:
    resp = await client.post(
        "/api/v1/service-requests",
        json={
            "category": "设施反馈",
            "title": title,
            "description": "教室投影仪无法开机，影响教学，请尽快安排处理。",
        },
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["data"]


async def _assign(db_session, client, request_id: str, assignee, admin_h) -> None:
    resp = await client.patch(
        f"/api/v1/admin/service-requests/{request_id}/assign",
        json={"assignee_id": str(assignee.id)},
        headers=admin_h,
    )
    assert resp.status_code == 200, resp.text


async def test_submit_generates_standard_request_no(client):
    headers = await _student_headers(client, "req1@test.edu")
    data = await _submit(client, headers)
    assert re.fullmatch(r"SR-\d{8}-\d{4}", data["request_no"])
    assert data["status"] == "PENDING"


async def test_cross_user_detail_forbidden(client):
    headers_a = await _student_headers(client, "reqA@test.edu")
    headers_b = await _student_headers(client, "reqB@test.edu")
    data = await _submit(client, headers_a)

    resp = await client.get(
        f"/api/v1/service-requests/{data['id']}", headers=headers_b
    )
    assert resp.status_code == 403


async def test_assign_promotes_pending_to_in_progress(client, db_session):
    headers = await _student_headers(client, "reqC@test.edu")
    data = await _submit(client, headers)
    teacher = await insert_user(db_session, email="assignee@test.edu", role="TEACHER")
    _, admin_h = await admin_headers(db_session)

    await _assign(db_session, client, data["id"], teacher, admin_h)
    detail = await client.get(
        f"/api/v1/service-requests/{data['id']}", headers=admin_h
    )
    assert detail.status_code == 200
    payload = detail.json()["data"]
    assert payload["status"] == "IN_PROGRESS"
    assert payload["assignee_id"] == str(teacher.id)


async def test_assign_rejects_student_assignee(client, db_session):
    headers = await _student_headers(client, "reqD@test.edu")
    data = await _submit(client, headers)
    student = await insert_user(db_session, email="badassignee@test.edu", role="STUDENT")
    _, admin_h = await admin_headers(db_session)

    resp = await client.patch(
        f"/api/v1/admin/service-requests/{data['id']}/assign",
        json={"assignee_id": str(student.id)},
        headers=admin_h,
    )
    assert resp.status_code == 400


async def test_process_requires_resolution_note_on_completion(client, db_session):
    headers = await _student_headers(client, "reqE@test.edu")
    data = await _submit(client, headers)
    teacher = await insert_user(db_session, email="processor@test.edu", role="TEACHER")
    _, admin_h = await admin_headers(db_session)
    await _assign(db_session, client, data["id"], teacher, admin_h)
    teacher_headers = bearer(
        create_access_token(
            user_id=str(teacher.id), role="TEACHER", tenant_id=str(teacher.tenant_id)
        )
    )

    resp = await client.patch(
        f"/api/v1/service-requests/{data['id']}/process",
        json={"status": "COMPLETED"},  # 缺 resolution_note
        headers=teacher_headers,
    )
    assert resp.status_code == 400


async def test_process_completion_flow(client, db_session):
    headers = await _student_headers(client, "reqF@test.edu")
    data = await _submit(client, headers)
    teacher = await insert_user(db_session, email="processor2@test.edu", role="TEACHER")
    _, admin_h = await admin_headers(db_session)
    await _assign(db_session, client, data["id"], teacher, admin_h)
    teacher_headers = bearer(
        create_access_token(
            user_id=str(teacher.id), role="TEACHER", tenant_id=str(teacher.tenant_id)
        )
    )

    resp = await client.patch(
        f"/api/v1/service-requests/{data['id']}/process",
        json={
            "status": "COMPLETED",
            "resolution_note": "已更换投影仪灯泡并验收通过。",
        },
        headers=teacher_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["status"] == "COMPLETED"

    assigned = await client.get(
        "/api/v1/service-requests/assigned", headers=teacher_headers
    )
    assert any(
        item["id"] == data["id"] for item in assigned.json()["data"]["items"]
    )

    mine = await client.get("/api/v1/service-requests/my", headers=headers)
    assert any(item["id"] == data["id"] for item in mine.json()["data"]["items"])