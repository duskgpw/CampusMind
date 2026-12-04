"""服务请求测试（R11）：唯一单号、跨用户隔离 403、指派流转闭环、resolution_note 强制。"""

import re

import pytest
import redis.asyncio as aioredis

from app.core.security import create_access_token
from app.modules.tickets.service import _shanghai_today
from tests.conftest import (
    TEST_REDIS_URL,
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

async def test_request_no_self_heals_after_redis_seq_reset(client):
    """M02-P1-03：Redis 序列水位被重置后应自愈，不触发 500，单号连续合法。"""
    headers = await _student_headers(client, "seq-heal@test.edu")
    first = await _submit(client, headers)
    assert re.fullmatch(r"SR-\d{8}-\d{4}", first["request_no"])

    date_str = _shanghai_today()
    seq_key = f"service_request_seq:{date_str}"
    redis_client = aioredis.from_url(TEST_REDIS_URL)
    try:
        # 模拟序列键被重置：下一次自增将生成与既有单号冲突的编号
        await redis_client.set(seq_key, 0)
    finally:
        await redis_client.aclose()

    # 若未自愈将命中唯一索引冲突并抛 500，_submit 断言 200/201 会失败
    second = await _submit(client, headers)
    assert re.fullmatch(r"SR-\d{8}-\d{4}", second["request_no"])
    first_tail = int(first["request_no"].rsplit("-", 1)[1])
    second_tail = int(second["request_no"].rsplit("-", 1)[1])
    assert second_tail == first_tail + 1


async def test_service_request_includes_requester_and_assignee_names(client, db_session):
    """M02-P1-04：响应应含 requester_name/assignee_name 且与用户 display_name 一致。"""
    await insert_user(
        db_session, email="named-student@test.edu", role="STUDENT", display_name="张三"
    )
    headers = await login_headers(client, "named-student@test.edu")
    data = await _submit(client, headers)
    assert data["requester_name"] == "张三"
    assert data["assignee_name"] is None

    teacher = await insert_user(
        db_session, email="named-teacher@test.edu", role="TEACHER", display_name="李老师"
    )
    _, admin_h = await admin_headers(db_session)
    await _assign(db_session, client, data["id"], teacher, admin_h)

    detail = await client.get(
        f"/api/v1/service-requests/{data['id']}", headers=admin_h
    )
    assert detail.status_code == 200
    payload = detail.json()["data"]
    assert payload["requester_name"] == "张三"
    assert payload["assignee_name"] == "李老师"


async def test_admin_list_supports_page_size_100(client, db_session):
    """M02-P1-01：管理列表 page_size=100 应正常返回（后端 le=100 契约）。"""
    headers = await _student_headers(client, "pagesize@test.edu")
    data = await _submit(client, headers)
    _, admin_h = await admin_headers(db_session)

    resp = await client.get(
        "/api/v1/admin/service-requests", params={"page_size": 100}, headers=admin_h
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["page_size"] == 100
    assert any(item["id"] == data["id"] for item in body["items"])