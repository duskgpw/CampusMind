"""Agent 管理 API 请求/响应 Schema（docs/API/01_API接口规范.md §8.1，冻结字段）。

响应字段与 §8.1 `AgentOut` / `AgentRunLogOut` 逐字段一致，禁止增删。
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AgentCreate(BaseModel):
    agent_key: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=100)
    duty_prompt: str = Field(min_length=1)
    supported_intents: list[str] = Field(default_factory=list)
    tool_whitelist: list[str] = Field(default_factory=list)
    model_type: str | None = Field(default=None, max_length=32)
    sort_order: int | None = Field(default=None, ge=0)


class AgentUpdate(BaseModel):
    # 均为「None/未提供 = 不修改」；用 model_fields_set 区分显式传值
    agent_key: str | None = Field(default=None, min_length=1, max_length=64)
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    duty_prompt: str | None = Field(default=None, min_length=1)
    supported_intents: list[str] | None = None
    tool_whitelist: list[str] | None = None
    model_type: str | None = Field(default=None, max_length=32)
    sort_order: int | None = Field(default=None, ge=0)


class AgentToggle(BaseModel):
    enabled: bool


class AgentTestResult(BaseModel):
    success: bool
    latency_ms: int
    message: str


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent_key: str
    display_name: str
    duty_prompt: str
    supported_intents: list[str]
    tool_whitelist: list[str]
    model_type: str
    enabled: bool
    sort_order: int
    created_at: datetime
    updated_at: datetime
    is_builtin: bool


class AgentRunLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    conversation_id: UUID | None = None
    user_id: UUID | None = None
    route_decision: str
    agents_involved: list[str]
    execution_mode: str
    duration_ms: int
    status: str
    result_summary: str | None = None
    error_code: str | None = None
    created_at: datetime