"""服务请求模块 Pydantic Schema（API_SPECIFICATION.md §6 / §7.3）。

枚举一律以 Pydantic 校验承载（C-DB-MODELS@1：库内为 VARCHAR 大写字符串）。
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

TicketStatus = Literal["PENDING", "IN_PROGRESS", "COMPLETED", "REJECTED"]


class ServiceRequestCreate(BaseModel):
    category: str = Field(default="综合咨询", max_length=64)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1)
    contact_info: str | None = Field(default=None, max_length=128)


class ServiceRequestProcess(BaseModel):
    status: Literal["IN_PROGRESS", "COMPLETED", "REJECTED"]
    resolution_note: str | None = None


class ServiceRequestAssign(BaseModel):
    assignee_id: str


class ServiceRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    request_no: str
    requester_id: UUID
    assignee_id: UUID | None
    assigned_by: UUID | None
    category: str
    title: str
    description: str
    contact_info: str | None
    status: str
    resolution_note: str | None
    assigned_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
    requester_name: str | None = None
    assignee_name: str | None = None