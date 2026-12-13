"""Wave2 P1-01/P1-09/10：通知/FAQ/指南工具入白名单、演示种子、doc_search 下推与 ef_search。"""

from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from app.models import Faq, Notice, Tenant
from app.modules.chat.tools import registry as registry_module
from app.modules.chat.tools.public_tools import (
    PUBLIC_TOOL_NAMES,
    doc_search,
    notices,
    service_guides,
)
from app.modules.knowledge.tasks import process_document
from tests.conftest import TEST_TENANT_CODE, admin_headers, insert_user, upload_knowledge_document

pytestmark = pytest.mark.anyio

_REQUIRED_TOOLS = ("notices", "faqs", "service_guides")
# V1.1 内置 Agent 键（`service` 为 V1.0 键，其白名单由 app/cli.py 的 DB 种子维护）
_WHITELIST_AGENTS = ("knowledge_agent", "business_execution", "personal_assistant")

_SAMPLE_TEXT_A = "学生证补办指南：携带身份证到学生处学籍科办理，缴纳工本费 10 元。"
_SAMPLE_TEXT_B = "学生证补办流程说明：先在校园助手提交申请，再到学生处领取新证。"


def _tool_ctx(user) -> SimpleNamespace:
    """构造工具运行时 ctx（身份只从 ctx.user 读取，与 ToolRuntime 口径一致）。"""
    return SimpleNamespace(
        user=SimpleNamespace(
            id=str(user.id), tenant_id=user.tenant_id, role=str(user.role)
        )
    )


def test_default_agent_tools_whitelist_and_registry():
    """P1-01：主力 Agent 默认白名单含 notices/faqs/service_guides，且工具均已注册。"""
    for agent_key in _WHITELIST_AGENTS:
        whitelist = registry_module.DEFAULT_AGENT_TOOLS[agent_key]
        for tool_name in _REQUIRED_TOOLS:
            assert tool_name in whitelist, f"{agent_key} 缺少 {tool_name}"
            assert registry_module.TOOL_REGISTRY.get(tool_name) is not None

    assert set(_REQUIRED_TOOLS) <= set(PUBLIC_TOOL_NAMES)
    specs = registry_module.TOOL_REGISTRY.specs(list(_REQUIRED_TOOLS))
    assert {spec["function"]["name"] for spec in specs} == set(_REQUIRED_TOOLS)


async def test_admin_published_notice_visible_to_ai_notices_tool(client, db_session):
    """管理员发布通知后，AI 的 notices 工具可检索到并返回可追溯来源 id。"""
    admin, admin_h = await admin_headers(db_session)
    resp = await client.post(
        "/api/v1/notices",
        json={"title": "校园网维护停网通知", "content": "本周六 22:00-24:00 校园网维护。"},
        headers=admin_h,
    )
    assert resp.status_code in (200, 201), resp.text
    notice_id = resp.json()["data"]["id"]

    result = await notices(_tool_ctx(admin), {"keyword": "校园网"}, db_session)
    items = result["items"]
    assert any(item["title"] == "校园网维护停网通知" for item in items)
    assert any(item["id"] == notice_id for item in items)
    assert result["total"] == len(items)


async def test_service_guides_tool_returns_published_guide(client, db_session):
    """service_guides 只读工具按租户/关键词返回已发布办事指南。"""
    admin, admin_h = await admin_headers(db_session)
    resp = await client.post(
        "/api/v1/admin/guides",
        json={
            "title": "校园卡补办指南",
            "department": "信息中心",
            "process_content": "持身份证到信息中心一楼办理，当场领卡。",
        },
        headers=admin_h,
    )
    assert resp.status_code in (200, 201), resp.text

    result = await service_guides(_tool_ctx(admin), {"keyword": "校园卡"}, db_session)
    assert any("校园卡补办" in item["title"] for item in result["items"])
    assert result["total"] == len(result["items"])


async def test_seed_v11_demo_adds_notices_and_faqs_idempotently(db_session):
    """演示种子补 3 条公告与 3 条 FAQ，重复执行不增行、不覆盖真实数据。"""
    from app.modules.campus_sim.seed_data import seed_v11_demo

    tenant = (
        await db_session.execute(select(Tenant).where(Tenant.code == TEST_TENANT_CODE))
    ).scalar_one()

    first = await seed_v11_demo(db_session, tenant_id=tenant.id)
    assert first["notices"] == 3
    assert first["faqs"] == 3

    # 真实数据：与演示公告同标题但独立主键，不得被种子覆盖
    teacher = await insert_user(db_session, email="seed-real@test.edu", role="TEACHER")
    db_session.add(
        Notice(
            tenant_id=tenant.id,
            title="图书馆期末复习期间延长开放时间",
            content="真实公告正文（非演示）",
            author_id=teacher.id,
        )
    )
    await db_session.commit()

    second = await seed_v11_demo(db_session, tenant_id=tenant.id)
    assert second["notices"] == first["notices"]
    assert second["faqs"] == first["faqs"]

    published = (
        await db_session.execute(
            select(Notice).where(Notice.tenant_id == tenant.id, Notice.status == "PUBLISHED")
        )
    ).scalars().all()
    assert len(published) == 4

    real = [row for row in published if row.content == "真实公告正文（非演示）"]
    assert len(real) == 1
    assert real[0].author_id == teacher.id

    faqs = (
        await db_session.execute(select(Faq).where(Faq.tenant_id == tenant.id))
    ).scalars().all()
    assert len(faqs) == 3
    assert all(faq.status == "PUBLISHED" for faq in faqs)


async def test_doc_search_pushes_document_filter_within_top_k(client, db_session, mock_llm):
    """P1-09/10：document_id 在 SQL 下推——top_k=1 时仍只返回目标文档切片并设置 ef_search。"""
    admin, admin_h = await admin_headers(db_session)
    doc_a = await upload_knowledge_document(
        client, admin_h, filename="a.txt", content=_SAMPLE_TEXT_A.encode("utf-8")
    )
    doc_b = await upload_knowledge_document(
        client, admin_h, filename="b.txt", content=_SAMPLE_TEXT_B.encode("utf-8")
    )
    for doc in (doc_a, doc_b):
        await process_document({"job_try": 1}, doc["id"])
    # 先固化 ctx（expire_all 后访问 ORM 属性会触发懒加载 IO），再刷新会话视图
    ctx = _tool_ctx(admin)
    db_session.expire_all()

    result = await doc_search(
        ctx,
        {"query": "学生证补办材料", "top_k": 1, "document_id": doc_a["id"]},
        db_session,
    )
    assert result["total"] >= 1
    document_ids = {item["document_id"] for item in result["items"]}
    assert document_ids == {doc_a["id"]}

    ef_search = (await db_session.execute(text("SHOW hnsw.ef_search"))).scalar_one()
    assert int(ef_search) == 100