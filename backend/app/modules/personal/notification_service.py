"""个人通知读取服务（V1.1_API_DESIGN.md §三.5，C-NOTIFY-READ@1）。

- 可见性唯一依据：business_notification_recipients.recipient_user_id == 当前用户；
  business_notifications.recipient_user_ids 仅是发布快照，不作权限依据；
- 非收件人一律 404（不泄露通知存在性），管理员无读取他人通知的入口；
- read_at 只允许 NULL → 时间单向写入，已读行不再改写，重复调用幂等；
- 本模块只做读取侧，发布写入（收件人展开）归 V11-P0-07。
"""

import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import NotFoundError
from app.common.schemas import PageData
from app.models import User
from app.modules.campus_sim.models import (
    BusinessNotification,
    BusinessNotificationRecipient,
)
from app.modules.personal.notification_schemas import NotificationOut


class NotificationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ---------- 查询 ----------

    async def list_notifications(
        self,
        *,
        user_id: uuid.UUID,
        page: int,
        page_size: int,
        unread_only: bool,
    ) -> PageData[NotificationOut]:
        conditions = [BusinessNotificationRecipient.recipient_user_id == user_id]
        if unread_only:
            conditions.append(BusinessNotificationRecipient.read_at.is_(None))

        stmt = (
            self._base_select()
            .where(*conditions)
            .order_by(
                BusinessNotification.created_at.desc(),
                BusinessNotification.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.session.execute(stmt)).all()

        count_stmt = (
            select(func.count())
            .select_from(BusinessNotificationRecipient)
            .where(*conditions)
        )
        total = (await self.session.execute(count_stmt)).scalar_one()

        items = [
            self._to_out(notification, sender_name, read_at)
            for notification, sender_name, read_at in rows
        ]
        return PageData[NotificationOut](
            items=items, total=total, page=page, page_size=page_size
        )

    async def get_notification(
        self, *, user_id: uuid.UUID, notification_id: uuid.UUID
    ) -> NotificationOut:
        notification, sender_name, read_at = await self._fetch_recipient_row(
            user_id=user_id, notification_id=notification_id
        )
        return self._to_out(notification, sender_name, read_at)

    # ---------- 已读 ----------

    async def mark_read(
        self, *, user_id: uuid.UUID, notification_id: uuid.UUID
    ) -> NotificationOut:
        notification, sender_name, read_at = await self._fetch_recipient_row(
            user_id=user_id, notification_id=notification_id
        )
        if read_at is not None:
            # 已读不可逆：已读行原样返回，不再改写 read_at
            return self._to_out(notification, sender_name, read_at)

        stmt = (
            update(BusinessNotificationRecipient)
            .where(
                BusinessNotificationRecipient.notification_id == notification_id,
                BusinessNotificationRecipient.recipient_user_id == user_id,
                BusinessNotificationRecipient.read_at.is_(None),
            )
            .values(read_at=func.now())
            .returning(BusinessNotificationRecipient.read_at)
        )
        written_at = (await self.session.execute(stmt)).scalar_one_or_none()
        await self.session.commit()

        if written_at is None:
            # 并发下另一请求已先写入：读回其时间，保证响应反映实际已读状态
            refresh = await self.session.execute(
                select(BusinessNotificationRecipient.read_at).where(
                    BusinessNotificationRecipient.notification_id == notification_id,
                    BusinessNotificationRecipient.recipient_user_id == user_id,
                )
            )
            written_at = refresh.scalar_one_or_none()

        return self._to_out(notification, sender_name, written_at)

    async def mark_all_read(self, *, user_id: uuid.UUID) -> int:
        stmt = (
            update(BusinessNotificationRecipient)
            .where(
                BusinessNotificationRecipient.recipient_user_id == user_id,
                BusinessNotificationRecipient.read_at.is_(None),
            )
            .values(read_at=func.now())
            .returning(BusinessNotificationRecipient.id)
        )
        updated_ids = (await self.session.execute(stmt)).scalars().all()
        await self.session.commit()
        return len(updated_ids)

    # ---------- 内部 ----------

    def _base_select(self):
        return (
            select(
                BusinessNotification,
                User.display_name.label("sender_name"),
                BusinessNotificationRecipient.read_at,
            )
            .select_from(BusinessNotificationRecipient)
            .join(
                BusinessNotification,
                BusinessNotification.id == BusinessNotificationRecipient.notification_id,
            )
            .join(User, User.id == BusinessNotification.sender_id, isouter=True)
        )

    async def _fetch_recipient_row(
        self, *, user_id: uuid.UUID, notification_id: uuid.UUID
    ) -> tuple[BusinessNotification, str | None, datetime | None]:
        stmt = self._base_select().where(
            BusinessNotificationRecipient.recipient_user_id == user_id,
            BusinessNotificationRecipient.notification_id == notification_id,
        )
        row = (await self.session.execute(stmt)).first()
        if row is None:
            # 非收件人与不存在的通知返回同一 404，不泄露存在性
            raise NotFoundError("通知不存在")
        notification, sender_name, read_at = row
        return notification, sender_name, read_at

    @staticmethod
    def _to_out(
        notification: BusinessNotification,
        sender_name: str | None,
        read_at: datetime | None,
    ) -> NotificationOut:
        return NotificationOut(
            id=notification.id,
            notice_type=notification.notice_type,
            title=notification.title,
            content=notification.content,
            sender_id=notification.sender_id,
            sender_name=sender_name,
            published_at=notification.published_at,
            created_at=notification.created_at,
            read_at=read_at,
        )