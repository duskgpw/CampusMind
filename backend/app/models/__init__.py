"""全部 ORM 模型的统一装配与导出（design.md C-DB-MODELS@1）。

alembic env.py 只需 import 本模块即可把全部表（V1.0 18 + V1.1 Personal/Agent 执行 8）注册进 Base.metadata。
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
from app.modules.personal.models import (
    AgentExecutionRecord,
    PersonalDocument,
    PersonalKnowledgeChunk,
    PersonalMemory,
    PersonalPreference,
    PersonalProfile,
    PersonalSchedule,
    PersonalTask,
)
from app.modules.quotas.models import QuotaPolicy
from app.modules.tenants.models import Tenant
from app.modules.tickets.models import ServiceRequest
from app.modules.campus_sim.models import (
    BusinessApplication,
    BusinessAssignment,
    BusinessAssignmentSubmission,
    BusinessNotification,
    BusinessNotificationRecipient,
    BusinessRepairOrder,
    SimClass,
    SimCourse,
    SimCourseEnrollment,
    SimExam,
    SimGrade,
)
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
    "PersonalProfile",
    "PersonalPreference",
    "PersonalMemory",
    "PersonalDocument",
    "PersonalKnowledgeChunk",
    "PersonalTask",
    "PersonalSchedule",
    "AgentExecutionRecord",
    "Faq",
    "ServiceGuide",
    "ServiceRequest",
    "AiModelConfig",
    "QuotaPolicy",
    "AiUsageLog",
    "AuditLog",
    "SimClass",
    "SimCourse",
    "SimCourseEnrollment",
    "SimExam",
    "SimGrade",
    "BusinessAssignment",
    "BusinessAssignmentSubmission",
    "BusinessRepairOrder",
    "BusinessNotification",
    "BusinessNotificationRecipient",
    "BusinessApplication",
]