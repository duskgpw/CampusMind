"""全部 ORM 模型的统一装配与导出（design.md C-DB-MODELS@1）。

alembic env.py 只需 import 本模块即可把 18 张表注册进 Base.metadata。
"""

from app.core.database import Base
from app.modules.ai_gateway.models import AiModelConfig, AiUsageLog
from app.modules.audit.models import AuditLog
from app.modules.chat.agent_models import AgentRegistry, AgentRunLog
from app.modules.chat.models import Conversation, Message
from app.modules.guides.models import Faq, ServiceGuide
from app.modules.knowledge.models import (
    KnowledgeCategory,
    KnowledgeChunk,
    KnowledgeDocument,
)
from app.modules.notices.models import Notice
from app.modules.quotas.models import QuotaPolicy
from app.modules.tenants.models import Tenant
from app.modules.tickets.models import ServiceRequest
from app.modules.users.models import RoleApplication, User

__all__ = [
    "Base",
    "Tenant",
    "User",
    "RoleApplication",
    "Conversation",
    "Message",
    "AgentRegistry",
    "AgentRunLog",
    "KnowledgeCategory",
    "KnowledgeDocument",
    "KnowledgeChunk",
    "Notice",
    "Faq",
    "ServiceGuide",
    "ServiceRequest",
    "AiModelConfig",
    "QuotaPolicy",
    "AiUsageLog",
    "AuditLog",
]