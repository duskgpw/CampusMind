"""chat 模块 Pydantic Schema（API_SPECIFICATION.md §4.1 / §4.2）。

请求/响应字段 100% 对齐 API_SPECIFICATION.md，禁止增删字段；
输入长度上限 2000 字与 quota_policies 种子约定一致，由 Pydantic 校验兜底。
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

INTENT_TYPES = (
    "CAMPUS_RAG",
    "SERVICE_GUIDE",
    "HYBRID",
    "GENERAL",
    "OUT_OF_SCOPE_PRIVATE",
)


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    message_count: int
    last_message_at: datetime
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    intent_type: str | None = None
    citations: list[dict] = []
    model_name: str | None = None
    is_fallback: bool = False
    created_at: datetime


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut] = []


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    stream: bool = True
    guide_context_id: uuid.UUID | None = None


class ChatMessageData(BaseModel):
    """stream=false 时包络 data 结构（C-CHAT-SSE@1 决策 3 + 阶段7 TC-R1 agents 透传）。"""

    user_message: MessageOut
    assistant_message: MessageOut
    remaining_quota: int | None
    agents: list[str] = []