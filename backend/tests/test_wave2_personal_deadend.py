"""Wave2 · T26 死端与过期口径回归（P1-12/13）。

覆盖：
- 过期记忆（expires_at < now）不进入授权上下文；无过期时间视为长期有效；
- 个人库上传在读取文件流后按 total_bytes + incoming_size <= 200MB 复检，超限 413；
- 教师催交端点对齐已注册动作 publish_class_notice（notice_type=ASSIGNMENT_REMINDER），
  确认不再落「未知动作 / 未在工具注册表登记」。
"""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.models import BusinessNotification, PersonalDocument, User
from app.modules.campus_sim.models import BusinessAssignment
from app.modules.personal.knowledge_service import PERSONAL_MAX_TOTAL_BYTES
from app.modules.personal.memory_service import PreferenceMemoryService
from app.modules.personal.models import PersonalMemory
from tests.conftest import insert_user, login_headers, register_user

pytestmark = pytest.mark.anyio


async def test_expired_memory_excluded_from_authorized_context(db_session):
    user = await insert_user(
        db_session, email=f"t26-mem-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )
    uid, tid = user.id, user.tenant_id
    now = datetime.now(UTC)

    def _memory(content: str, expires_at: datetime | None) -> PersonalMemory:
        return PersonalMemory(
            tenant_id=tid,
            user_id=uid,
            memory_type="PREFERENCE",
            memory_source="USER_EXPLICIT",
            content=content,
            is_confirmed=True,
            expires_at=expires_at,
        )

    db_session.add_all(
        [
            _memory("有效记忆", now + timedelta(days=1)),
            _memory("已过期记忆", now - timedelta(days=1)),
            _memory("长期记忆", None),
        ]
    )
    await db_session.commit()

    ctx = await PreferenceMemoryService(
        db_session, SimpleNamespace(id=uid, tenant_id=tid)
    ).build_authorized_context()

    contents = {memory.content for memory in ctx.memories}
    assert "有效记忆" in contents
    assert "长期记忆" in contents
    assert "已过期记忆" not in contents


async def test_personal_upload_recheck_over_total_bytes_returns_413(client, db_session):
    email = f"t26-kb-{uuid.uuid4().hex[:8]}@test.edu"
    await register_user(client, email)
    headers = await login_headers(client, email)
    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()

    # 预置一份刚好差 1 字节到 200MB 的文档：预检（当前总量 < 上限）通过，读流后复检越界。
    db_session.add(
        PersonalDocument(
            tenant_id=user.tenant_id,
            owner_id=user.id,
            document_name="seed-near-cap",
            file_name="seed.txt",
            file_ext="txt",
            file_size_bytes=PERSONAL_MAX_TOTAL_BYTES - 1,
            file_hash_sha256="a" * 64,
            storage_path=f"personal/{user.id}/seed.txt",
            processing_status="ready",
        )
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/personal/knowledge/documents",
        data={"title": "超限文档"},
        files={"file": ("big.txt", b"ab", "text/plain")},
        headers=headers,
    )
    assert resp.status_code == 413, resp.text
    assert resp.json()["code"] == "FILE_TOO_LARGE"

    stored = int(
        (
            await db_session.execute(
                select(func.count(PersonalDocument.id)).where(
                    PersonalDocument.owner_id == user.id,
                    PersonalDocument.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )
    assert stored == 1


async def test_teacher_reminder_aligns_registered_action(client, db_session):
    teacher = await insert_user(
        db_session, email=f"t26-teacher-{uuid.uuid4().hex[:8]}@test.edu", role="TEACHER"
    )
    teacher_id = teacher.id
    tenant_id = teacher.tenant_id
    headers = await login_headers(client, teacher.email)

    assignment_id = uuid.uuid4()
    db_session.add(
        BusinessAssignment(
            id=assignment_id,
            tenant_id=tenant_id,
            teacher_id=teacher_id,
            class_id=None,
            title="T26 催交作业",
            status="open",
        )
    )
    await db_session.commit()

    draft_resp = await client.post(
        "/api/v1/personal/tasks",
        json={
            "mode": "draft",
            "title": "作业提交提醒",
            "source_type": "AGENT",
            "task_category": "NOTICE",
            "pending_action_type": "publish_class_notice",
            "pending_action_payload": {
                "notice_type": "ASSIGNMENT_REMINDER",
                "assignment_id": str(assignment_id),
                "title": "《T26 催交作业》提交提醒",
                "notice_content": "请尚未提交的同学尽快补交。",
            },
        },
        headers=headers,
    )
    assert draft_resp.status_code == 201, draft_resp.text
    draft = draft_resp.json()["data"]

    resp = await client.post(
        f"/api/v1/teacher/assignments/{assignment_id}/reminders",
        json={
            "task_id": draft["id"],
            "confirmation_nonce": draft["confirmation"]["nonce"],
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert "未知动作" not in resp.text
    assert "未在工具注册表登记" not in resp.text
    assert resp.json()["data"]["status"] == "completed"

    await db_session.rollback()
    notification_count = int(
        (
            await db_session.execute(
                select(func.count(BusinessNotification.id)).where(
                    BusinessNotification.tenant_id == tenant_id,
                    BusinessNotification.sender_id == teacher_id,
                )
            )
        ).scalar_one()
    )
    assert notification_count == 1