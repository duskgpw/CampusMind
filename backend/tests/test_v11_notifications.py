"""V1.1 学生通知读取与已读（T12 / C-NOTIFY-READ@1）。

- 四个端点：列表（PageData + unread_only）、详情、单条已读、全部已读。
- 可见性唯一依据 `recipient_user_id == current_user.id`；非收件人一律 404。
- `read_at` 单向写入；read-all 返回递减的 `updated_count`。
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import User
from app.modules.campus_sim.models import (
    BusinessNotification,
    BusinessNotificationRecipient,
)
from tests.conftest import insert_user, login_headers, register_user

pytestmark = pytest.mark.anyio

TZ = timezone(timedelta(hours=8))


async def _recipient(client, db_session, email: str) -> tuple[User, dict]:
    await register_user(client, email)
    headers = await login_headers(client, email)
    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
    return user, headers


async def _seed_notifications(
    db_session, *, sender: User, recipient: User, count: int = 3, read_first: bool = True
) -> list[BusinessNotification]:
    notifications: list[BusinessNotification] = []
    for index in range(count):
        notification = BusinessNotification(
            tenant_id=sender.tenant_id,
            sender_id=sender.id,
            notice_type="CLASS",
            title=f"通知-{index}",
            content=f"通知内容-{index}",
            recipient_user_ids=[str(recipient.id)],
            recipient_count=1,
            status="published",
            published_at=datetime.now(tz=TZ) - timedelta(minutes=index),
        )
        db_session.add(notification)
        await db_session.flush()
        db_session.add(
            BusinessNotificationRecipient(
                tenant_id=sender.tenant_id,
                notification_id=notification.id,
                recipient_user_id=recipient.id,
                read_at=datetime.now(tz=TZ) - timedelta(hours=1)
                if (read_first and index == 0)
                else None,
            )
        )
        notifications.append(notification)
    await db_session.commit()
    return notifications


async def test_list_notifications_with_unread_filter(client, db_session):
    sender = await insert_user(db_session, email="v11-notify-sender@test.edu", role="TEACHER")
    recipient, headers = await _recipient(client, db_session, "v11-notify-a@test.edu")
    await _seed_notifications(db_session, sender=sender, recipient=recipient, count=3)

    listed = await client.get("/api/v1/personal/notifications", headers=headers)
    assert listed.status_code == 200, listed.text
    data = listed.json()["data"]
    assert data["total"] == 3
    assert len(data["items"]) == 3
    assert {item["title"] for item in data["items"]} == {"通知-0", "通知-1", "通知-2"}
    assert any(item["read_at"] is not None for item in data["items"])

    unread = await client.get(
        "/api/v1/personal/notifications", params={"unread_only": True}, headers=headers
    )
    assert unread.status_code == 200, unread.text
    assert unread.json()["data"]["total"] == 2
    assert all(item["read_at"] is None for item in unread.json()["data"]["items"])


async def test_get_detail_and_non_recipient_404(client, db_session):
    sender = await insert_user(db_session, email="v11-notify-sender2@test.edu", role="TEACHER")
    recipient, headers = await _recipient(client, db_session, "v11-notify-b@test.edu")
    _, other_headers = await _recipient(client, db_session, "v11-notify-c@test.edu")
    notifications = await _seed_notifications(db_session, sender=sender, recipient=recipient)

    detail = await client.get(
        f"/api/v1/personal/notifications/{notifications[1].id}", headers=headers
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["title"] == "通知-1"

    hidden = await client.get(
        f"/api/v1/personal/notifications/{notifications[1].id}", headers=other_headers
    )
    assert hidden.status_code == 404
    assert hidden.json()["code"] == "NOT_FOUND"

    other_list = await client.get("/api/v1/personal/notifications", headers=other_headers)
    assert other_list.json()["data"]["total"] == 0


async def test_mark_read_is_one_way_and_idempotent(client, db_session):
    sender = await insert_user(db_session, email="v11-notify-sender3@test.edu", role="TEACHER")
    recipient, headers = await _recipient(client, db_session, "v11-notify-d@test.edu")
    notifications = await _seed_notifications(db_session, sender=sender, recipient=recipient)
    target = notifications[1]

    first = await client.post(
        f"/api/v1/personal/notifications/{target.id}/read", headers=headers
    )
    assert first.status_code == 200, first.text
    read_at = first.json()["data"]["read_at"]
    assert read_at is not None

    second = await client.post(
        f"/api/v1/personal/notifications/{target.id}/read", headers=headers
    )
    assert second.status_code == 200, second.text
    assert second.json()["data"]["read_at"] == read_at  # 单向写入，不刷新时间

    await db_session.rollback()
    row = (
        await db_session.execute(
            select(BusinessNotificationRecipient).where(
                BusinessNotificationRecipient.notification_id == target.id,
                BusinessNotificationRecipient.recipient_user_id == recipient.id,
            )
        )
    ).scalar_one()
    assert row.read_at is not None


async def test_read_all_updated_count_decreases(client, db_session):
    sender = await insert_user(db_session, email="v11-notify-sender4@test.edu", role="TEACHER")
    recipient, headers = await _recipient(client, db_session, "v11-notify-e@test.edu")
    _, other_headers = await _recipient(client, db_session, "v11-notify-f@test.edu")
    await _seed_notifications(db_session, sender=sender, recipient=recipient, count=3)

    first = await client.post("/api/v1/personal/notifications/read-all", headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["updated_count"] == 2  # 3 条中 1 条已读

    second = await client.post("/api/v1/personal/notifications/read-all", headers=headers)
    assert second.status_code == 200, second.text
    assert second.json()["data"]["updated_count"] == 0

    unread = await client.get(
        "/api/v1/personal/notifications", params={"unread_only": True}, headers=headers
    )
    assert unread.json()["data"]["total"] == 0

    # 无收件明细的其他用户 read-all 命中 0 行
    other = await client.post(
        "/api/v1/personal/notifications/read-all", headers=other_headers
    )
    assert other.json()["data"]["updated_count"] == 0


async def test_non_recipient_cannot_mark_read(client, db_session):
    sender = await insert_user(db_session, email="v11-notify-sender5@test.edu", role="TEACHER")
    recipient, headers = await _recipient(client, db_session, "v11-notify-g@test.edu")
    _, other_headers = await _recipient(client, db_session, "v11-notify-h@test.edu")
    notifications = await _seed_notifications(db_session, sender=sender, recipient=recipient)

    resp = await client.post(
        f"/api/v1/personal/notifications/{notifications[2].id}/read", headers=other_headers
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"

    await db_session.rollback()
    row = (
        await db_session.execute(
            select(BusinessNotificationRecipient).where(
                BusinessNotificationRecipient.notification_id == notifications[2].id
            )
        )
    ).scalar_one()
    assert row.recipient_user_id == recipient.id
    assert row.read_at is None