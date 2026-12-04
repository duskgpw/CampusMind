"""租户公开配置 Schema（API_SPECIFICATION.md §2.1）。字段集合禁止增删。"""

from pydantic import BaseModel


class TenantPublicConfig(BaseModel):
    name: str
    welcome_title: str
    welcome_message: str | None
    suggested_questions: list[str]
    ticket_disclaimer: str