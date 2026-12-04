"""审计日志响应 Schema（API_SPECIFICATION.md §7.4 `GET /api/v1/admin/audit-logs`）。

分页由 common.schemas.PageData[AuditLogOut] 组装；查询参数在 T5 的 router 中定义。
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_id: UUID
    actor_name: str | None = None
    action: str
    target_type: str
    target_id: str | None = None
    detail: dict
    ip_address: str | None = None
    created_at: datetime