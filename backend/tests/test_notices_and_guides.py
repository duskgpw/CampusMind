"""通知与 FAQ/指南测试（R11）：角色发布边界、作者归属校验、管理员下架、师生只读过滤。"""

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


def _teacher_headers(user) -> dict:
    return bearer(
        create_access_token(
            user_id=str(user.id), role="TEACHER", tenant_id=str(user.tenant_id)
        )
    )


async def _publish_notice(client, headers, title) -> dict:
    resp = await client.post(
        "/api/v1/notices",
        json={"title": title, "content": "通知正文内容"},
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["data"]


async def test_student_cannot_publish_notice(client, db_session):
    await register_user(client, "stu-notice@test.edu")
    headers = await login_headers(client, "stu-notice@test.edu")
    resp = await client.post(
        "/api/v1/notices",
        json={"title": "学生越权通知", "content": "不应发布成功"},
        headers=headers,
    )
    assert resp.status_code == 403


async def test_teacher_cannot_edit_or_delete_others_notice(client, db_session):
    teacher_a = await insert_user(db_session, email="notice-a@test.edu", role="TEACHER")
    teacher_b = await insert_user(db_session, email="notice-b@test.edu", role="TEACHER")
    notice = await _publish_notice(
        client, _teacher_headers(teacher_a), "教师A的通知"
    )

    resp = await client.patch(
        f"/api/v1/notices/{notice['id']}",
        json={"title": "教师B篡改"},
        headers=_teacher_headers(teacher_b),
    )
    assert resp.status_code == 403

    resp = await client.delete(
        f"/api/v1/notices/{notice['id']}", headers=_teacher_headers(teacher_b)
    )
    assert resp.status_code == 403


async def test_admin_offline_notice_hidden_from_students(client, db_session):
    teacher = await insert_user(db_session, email="notice-c@test.edu", role="TEACHER")
    notice = await _publish_notice(client, _teacher_headers(teacher), "待下架通知")
    _, admin_h = await admin_headers(db_session)

    resp = await client.patch(
        f"/api/v1/notices/{notice['id']}",
        json={"status": "OFFLINE"},
        headers=admin_h,
    )
    assert resp.status_code == 200

    await register_user(client, "stu-read@test.edu")
    headers = await login_headers(client, "stu-read@test.edu")
    listing = await client.get("/api/v1/notices", headers=headers)
    items = listing.json()["data"]["items"]
    assert all(item["id"] != notice["id"] for item in items)
    detail = await client.get(f"/api/v1/notices/{notice['id']}", headers=headers)
    assert detail.status_code in (403, 404)


async def test_admin_can_delete_any_notice(client, db_session):
    teacher = await insert_user(db_session, email="notice-d@test.edu", role="TEACHER")
    notice = await _publish_notice(
        client, _teacher_headers(teacher), "管理员删除目标"
    )
    _, admin_h = await admin_headers(db_session)

    resp = await client.delete(f"/api/v1/notices/{notice['id']}", headers=admin_h)
    assert resp.status_code == 200

    await register_user(client, "stu-read2@test.edu")
    headers = await login_headers(client, "stu-read2@test.edu")
    listing = await client.get("/api/v1/notices", headers=headers)
    items = listing.json()["data"]["items"]
    assert all(item["id"] != notice["id"] for item in items)


async def test_faq_visibility_and_keyword_filter(client, db_session):
    _, admin_h = await admin_headers(db_session)
    resp = await client.post(
        "/api/v1/admin/faqs",
        json={
            "question": "如何补办学生证？",
            "answer": "到学生处办理。",
            "category": "教务",
        },
        headers=admin_h,
    )
    assert resp.status_code in (200, 201), resp.text

    offline_resp = await client.post(
        "/api/v1/admin/faqs",
        json={"question": "隐藏问题条目", "answer": "不可见内容。"},
        headers=admin_h,
    )
    assert offline_resp.status_code in (200, 201)
    offline_id = offline_resp.json()["data"]["id"]
    resp = await client.patch(
        f"/api/v1/admin/faqs/{offline_id}",
        json={"status": "OFFLINE"},
        headers=admin_h,
    )
    assert resp.status_code == 200

    await register_user(client, "stu-faq@test.edu")
    headers = await login_headers(client, "stu-faq@test.edu")
    listing = await client.get("/api/v1/faqs", headers=headers)
    listing_data = listing.json()["data"]
    faq_items = listing_data["items"] if isinstance(listing_data, dict) else listing_data
    questions = [item["question"] for item in faq_items]
    assert "如何补办学生证？" in questions
    assert "隐藏问题条目" not in questions

    filtered = await client.get("/api/v1/faqs?keyword=补办", headers=headers)
    filtered_data = filtered.json()["data"]
    filtered_items = filtered_data["items"] if isinstance(filtered_data, dict) else filtered_data
    assert any("补办" in item["question"] for item in filtered_items)


async def test_guide_list_and_detail(client, db_session):
    _, admin_h = await admin_headers(db_session)
    resp = await client.post(
        "/api/v1/admin/guides",
        json={
            "title": "学籍证明开具指南",
            "department": "教务处",
            "process_content": "第一步：填写申请表；第二步：教务处盖章。",
        },
        headers=admin_h,
    )
    assert resp.status_code in (200, 201), resp.text
    guide_id = resp.json()["data"]["id"]

    await register_user(client, "stu-guide@test.edu")
    headers = await login_headers(client, "stu-guide@test.edu")
    listing = await client.get("/api/v1/guides", headers=headers)
    assert any(
        guide["id"] == guide_id for guide in listing.json()["data"]["items"]
    )
    detail = await client.get(f"/api/v1/guides/{guide_id}", headers=headers)
    assert detail.status_code == 200
    assert "学籍证明" in detail.json()["data"]["title"]