"""V1.1 契约与基线回归（T1/T2 结构、REQ-BASE-01 装配、REQ-BASE-03 收尾项）。

- REQ-DB-01/02/03：37 表清单、ORM 注册、部分唯一索引、迁移版本链与 `0004` 三段逆序。
  迁移相关只做源码/结构断言，不重跑 alembic（避免测试依赖外部命令与外部库）。
- REQ-BASE-01：`main.py` 四个 personal router 的装配顺序（tenant_router 首位）。
- REQ-BASE-03：`max_input_chars` 动态上限、超长消息 400 且不消耗分钟限流桶、
  后台路由统一取 `get_client_ip(request)`。
"""

import uuid
from pathlib import Path

import pytest
from sqlalchemy import select, text

import app.models as models_module
from app.core import redis as redis_module
from app.core.database import Base
from app.models import AgentRegistry, AgentRunLog, PersonalProfile, Tenant, User
from app.modules.campus_sim.models import BusinessNotificationRecipient
from app.modules.personal.models import (
    PersonalDocument,
    PersonalKnowledgeChunk,
    PersonalTask,
)
from app.modules.quotas.service import DEFAULT_MAX_INPUT_CHARS, QuotaService
from tests.conftest import login_headers, register_user, seed_quota_policy

_BACKEND = Path(__file__).resolve().parents[1]
_APP = _BACKEND / "app"

# V1.1_DATABASE_DESIGN.md：37 张表（V1.0 18 + V1.1 19）
EXPECTED_TABLES = {
    "tenants",
    "users",
    "role_applications",
    "conversations",
    "messages",
    "agent_registry",
    "agent_run_logs",
    "knowledge_categories",
    "knowledge_documents",
    "knowledge_chunks",
    "notices",
    "personal_profiles",
    "personal_preferences",
    "personal_memories",
    "personal_documents",
    "personal_knowledge_chunks",
    "personal_tasks",
    "personal_schedules",
    "agent_execution_records",
    "faqs",
    "service_guides",
    "service_requests",
    "ai_model_configs",
    "quota_policies",
    "ai_usage_logs",
    "audit_logs",
    "sim_classes",
    "sim_courses",
    "sim_course_enrollments",
    "sim_exams",
    "sim_grades",
    "business_assignments",
    "business_assignment_submissions",
    "business_repair_orders",
    "business_notifications",
    "business_notification_recipients",
    "business_applications",
}


def _index(table, name: str):
    indexes = {index.name: index for index in table.indexes}
    assert name in indexes, f"{table.name} 缺少索引 {name}"
    return indexes[name]


# ---------- T1/T2：metadata 结构 ----------


def test_metadata_table_inventory_is_37():
    assert len(EXPECTED_TABLES) == 37
    assert set(Base.metadata.tables) == EXPECTED_TABLES
    assert len(Base.metadata.tables) == 37


def test_models_exports_all_registered_classes():
    # __all__ 含 Base + 37 个 ORM 类
    assert len(models_module.__all__) == 38
    exported = set(models_module.__all__) - {"Base"}
    assert len(exported) == 37
    for name in exported:
        model = getattr(models_module, name)
        assert model.__tablename__ in EXPECTED_TABLES


def test_extension_columns_and_class_id_has_no_fk():
    # T1：agent_registry.allowed_roles、agent_run_logs.personal_task_id / message_id
    assert "allowed_roles" in AgentRegistry.__table__.c
    assert "personal_task_id" in AgentRunLog.__table__.c
    assert "message_id" in AgentRunLog.__table__.c
    # class_id 仅普通列，外键由 0004 补建（ORM 不得声明 FK）
    column = PersonalProfile.__table__.c.class_id
    assert column.nullable is True
    assert not column.foreign_keys


def test_partial_unique_indexes_declared():
    doc_index = _index(PersonalDocument.__table__, "uq_personal_docs_owner_hash")
    assert doc_index.unique is True
    assert "deleted_at IS NULL" in str(doc_index.dialect_options["postgresql"]["where"])

    task_index = _index(PersonalTask.__table__, "uq_personal_tasks_idem")
    assert task_index.unique is True
    assert "idempotency_key IS NOT NULL" in str(
        task_index.dialect_options["postgresql"]["where"]
    )

    chunk_index = _index(PersonalKnowledgeChunk.__table__, "uq_personal_chunks_doc_idx")
    assert chunk_index.unique is True

    recipient_index = _index(
        BusinessNotificationRecipient.__table__, "uq_notification_recipient"
    )
    assert recipient_index.unique is True


def test_migration_chain_and_0004_three_sections_are_reversible():
    mig_0003 = (_BACKEND / "alembic" / "versions" / "0003_v11_personal_and_agents.py").read_text(
        encoding="utf-8"
    )
    mig_0004 = (_BACKEND / "alembic" / "versions" / "0004_v11_campus_sim_business.py").read_text(
        encoding="utf-8"
    )

    assert 'revision: str = "0003"' in mig_0003
    assert 'down_revision: str | None = "0002"' in mig_0003
    assert 'revision: str = "0004"' in mig_0004
    assert 'down_revision: str | None = "0003"' in mig_0004

    # 0003 只建 Personal 8 表与两处扩列；不得出现 sim_* 引用（FK 由 0004 补建）
    up_0003 = mig_0003[mig_0003.index("def upgrade") : mig_0003.index("def downgrade")]
    assert '"sim_' not in up_0003
    assert "fk_agent_run_logs_personal_task" in up_0003
    assert up_0003.count("op.create_foreign_key") == 1

    # 0004 三段顺序：sim 5 表 → FK → business 6 表
    up_0004 = mig_0004[mig_0004.index("def upgrade") : mig_0004.index("def downgrade")]
    sim_pos = up_0004.index('"sim_classes"')
    fk_pos = up_0004.index('"fk_personal_profiles_class_id"')
    business_pos = up_0004.index('"business_assignments"')
    assert sim_pos < fk_pos < business_pos

    # downgrade 逆序：business 先撤、FK 次之、sim 最后
    down_0004 = mig_0004[mig_0004.index("def downgrade") :]
    assert down_0004.index('"business_applications"') < down_0004.index('"sim_classes"')
    assert down_0004.index('"fk_personal_profiles_class_id"') < down_0004.index('"sim_classes"')


@pytest.mark.anyio
async def test_test_db_schema_matches_metadata(db_session):
    """测试库经会话前重建后，public schema 的表集合应与 Base.metadata 一致。"""
    rows = (
        await db_session.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            )
        )
    ).scalars().all()
    assert set(rows) == EXPECTED_TABLES


# ---------- T9/REQ-BASE-01：router 装配 ----------


def test_main_includes_four_personal_routers_in_order():
    source = (_APP / "main.py").read_text(encoding="utf-8")
    includes = [
        line.strip()
        for line in source.splitlines()
        if line.strip().startswith("app.include_router(")
    ]
    assert includes, "main.py 未找到 include_router"
    assert "tenant_router" in includes[0]

    positions = {
        name: next(i for i, line in enumerate(includes) if name in line)
        for name in (
            "personal_profile_router",
            "personal_knowledge_router",
            "personal_task_router",
            "personal_notification_router",
        )
    }
    assert positions["personal_profile_router"] < positions["personal_knowledge_router"]
    assert positions["personal_knowledge_router"] < positions["personal_task_router"]
    assert positions["personal_task_router"] < positions["personal_notification_router"]


# ---------- T11/REQ-BASE-03：输入长度与限流桶 ----------


@pytest.mark.anyio
async def test_overlong_message_returns_400_without_consuming_rate_bucket(
    client, db_session, mock_llm
):
    await seed_quota_policy(db_session, role="STUDENT", daily=30, rate=6, max_chars=5)
    await register_user(client, "v11-len@test.edu")
    headers = await login_headers(client, "v11-len@test.edu")
    user = (
        await db_session.execute(select(User).where(User.email == "v11-len@test.edu"))
    ).scalar_one()
    created = await client.post(
        "/api/v1/conversations", json={"title": "长度校验"}, headers=headers
    )
    assert created.status_code in (200, 201), created.text
    conversation_id = created.json()["data"]["id"]

    redis = redis_module.get_redis()
    rate_key = f"rl:{user.id}:60s"
    assert await redis.zcard(rate_key) == 0

    resp = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        json={"content": "123456", "stream": True},
        headers=headers,
    )
    assert resp.status_code == 400, resp.text
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json()["code"] == "BAD_REQUEST"
    assert "5" in resp.json()["message"]  # 提示的是角色策略值而非硬编码 2000
    # 400 发生在 SSE 开启与 precheck 之前：分钟限流桶必须保持为空
    assert await redis.zcard(rate_key) == 0

    ok = await client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        json={"content": "12345", "stream": False},
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    assert await redis.zcard(rate_key) == 1  # 合法请求才计入限流桶


@pytest.mark.anyio
async def test_max_input_chars_comes_from_role_policy(db_session):
    tenant = (
        await db_session.execute(select(Tenant).where(Tenant.code == "ynufe"))
    ).scalar_one()
    await seed_quota_policy(db_session, role="STUDENT", daily=30, rate=6, max_chars=7)
    service = QuotaService(db_session, redis_module.get_redis(), str(tenant.id))

    assert await service.get_max_input_chars("STUDENT") == 7
    assert await service.get_max_input_chars("TEACHER") == DEFAULT_MAX_INPUT_CHARS == 2000


def test_admin_routers_use_get_client_ip():
    knowledge_src = (_APP / "modules" / "knowledge" / "admin_router.py").read_text(
        encoding="utf-8"
    )
    gateway_src = (_APP / "modules" / "ai_gateway" / "admin_router.py").read_text(
        encoding="utf-8"
    )
    for source in (knowledge_src, gateway_src):
        assert "get_client_ip(request)" in source
        assert "request.client.host" not in source