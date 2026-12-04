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

async def test_student_cannot_patch_or_delete_notice(client, db_session):
    """M02-P1-02：学生调用通知 PATCH/DELETE 应返回 403（路由角色守卫）。"""
    teacher = await insert_user(db_session, email="guard-teacher@test.edu", role="TEACHER")
    notice = await _publish_notice(client, _teacher_headers(teacher), "越权目标通知")

    await register_user(client, "guard-stu@test.edu")
    stu_h = await login_headers(client, "guard-stu@test.edu")

    resp = await client.patch(
        f"/api/v1/notices/{notice['id']}",
        json={"title": "学生篡改"},
        headers=stu_h,
    )
    assert resp.status_code == 403

    resp = await client.delete(f"/api/v1/notices/{notice['id']}", headers=stu_h)
    assert resp.status_code == 403


async def test_demoted_teacher_cannot_patch_or_delete_own_notice(client, db_session):
    """M02-P1-02：教师发布通知后被降级为学生，再用原令牌改/删应 403（DB 实时角色校验）。"""
    teacher = await insert_user(db_session, email="demote-teacher@test.edu", role="TEACHER")
    old_headers = _teacher_headers(teacher)  # 令牌角色声明仍为 TEACHER
    notice = await _publish_notice(client, old_headers, "降级前发布的通知")

    teacher.role = "STUDENT"
    await db_session.commit()

    resp = await client.patch(
        f"/api/v1/notices/{notice['id']}",
        json={"title": "降级后篡改"},
        headers=old_headers,
    )
    assert resp.status_code == 403

    resp = await client.delete(f"/api/v1/notices/{notice['id']}", headers=old_headers)
    assert resp.status_code == 403


async def test_guide_external_link_protocol_validation(client, db_session):
    """M02-P2-01：external_link 仅允许 http(s)://；javascript:/ftp: 等非法协议被拒（400）。"""
    _, admin_h = await admin_headers(db_session)
    base = {
        "title": "外链协议校验指南",
        "department": "教务处",
        "process_content": "办理流程说明。",
    }

    for bad in ("javascript:alert(1)", "ftp://example.com/file"):
        resp = await client.post(
            "/api/v1/admin/guides", json={**base, "external_link": bad}, headers=admin_h
        )
        assert resp.status_code == 400, f"{bad} 应被拒: {resp.text}"

    ok = await client.post(
        "/api/v1/admin/guides",
        json={**base, "external_link": "https://jwc.ynufe.edu.cn/guide"},
        headers=admin_h,
    )
    assert ok.status_code in (200, 201), ok.text
    assert ok.json()["data"]["external_link"] == "https://jwc.ynufe.edu.cn/guide"

async def _assert_admin_pagination_boundary(client, admin_h, path: str) -> None:
    """管理列表分页边界：page_size=100 → 200（data=items/page_size），101 → 400 VALIDATION_ERROR。"""
    ok = await client.get(path, params={"page_size": 100}, headers=admin_h)
    assert ok.status_code == 200, ok.text
    data = ok.json()["data"]
    assert data["page_size"] == 100
    assert isinstance(data["items"], list)

    bad = await client.get(path, params={"page_size": 101}, headers=admin_h)
    assert bad.status_code == 400, bad.text
    assert bad.json()["code"] == "VALIDATION_ERROR"


async def test_admin_notices_list_page_size_boundary(client, db_session):
    """M02-P1-01：管理端通知列表 page_size=100 正常、101 被拒（400）。"""
    _, admin_h = await admin_headers(db_session)
    await _assert_admin_pagination_boundary(client, admin_h, "/api/v1/admin/notices")


async def test_admin_faqs_list_page_size_boundary(client, db_session):
    """M02-P1-01：管理端 FAQ 列表 page_size=100 正常、101 被拒（400）。"""
    _, admin_h = await admin_headers(db_session)
    await _assert_admin_pagination_boundary(client, admin_h, "/api/v1/admin/faqs")


async def test_admin_guides_list_page_size_boundary(client, db_session):
    """M02-P1-01：管理端指南列表 page_size=100 正常、101 被拒（400）。"""
    _, admin_h = await admin_headers(db_session)
    await _assert_admin_pagination_boundary(client, admin_h, "/api/v1/admin/guides")