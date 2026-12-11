"""个人通知读取 Schema（V1.1_API_DESIGN.md §三.5，C-NOTIFY-READ@1）。

可见性由 business_notification_recipients 收件明细决定，响应只暴露收件人可见字段；
read_at 为 NULL 表示未读，非空即已读（单向不可逆）。
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class NotificationOut(BaseModel):
    """收件人视角的通知：id 为 business_notifications.id，read_at 取自本人明细行。"""

    id: UUID
    notice_type: str
    title: str
    content: str
    sender_id: UUID
    sender_name: str | None = None
    published_at: datetime | None = None
    created_at: datetime
    read_at: datetime | None = None


class NotificationReadAllResult(BaseModel):
    updated_count: int = Field(ge=0)