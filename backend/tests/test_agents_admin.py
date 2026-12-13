"""Agent 管理 API 契约测试（docs/API/01_API接口规范.md §8）。

覆盖：8 端点、内置保护、写操作审计、执行日志只读、跨租户 404、ADMIN 守卫。
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.security import create_access_token, encrypt_api_key, mask_api_key
from app.models import AgentRegistry, AgentRunLog, AiModelConfig, AuditLog, Tenant
from tests.conftest import TEST_TENANT_CODE, admin_headers, insert_user

pytestmark = pytest.mark.anyio

BUILTIN_KEYS = ("master", "campus_qa", "academic", "campus_life", "service")
AGENT_FIELDS = {
    "id",
    "agent_key",
    "display_name",
    "duty_prompt",
    "supported_intents",
    "tool_whitelist",
    "model_type",
    "enabled",
    "sort_order",
    "created_at",
    "updated_at",
    "is_builtin",
}
LOG_FIELDS = {
    "id",
    "task_id",
    "conversation_id",
    "user_id",
    "route_decision",
    "agents_involved",
    "execution_mode",
    "duration_ms",
    "status",
    "result_summary",
    "error_code",
    "created_at",
}


async def _tenant_id(session) -> uuid.UUID:
    tenant = (
        await session.execute(select(Tenant).where(Tenant.code == TEST_TENANT_CODE))
    ).scalar_one()
    return tenant.id


async def _seed_agents(session, keys=BUILTIN_KEYS) -> dict[str, AgentRegistry]:
    tenant_id = await _tenant_id(session)
    agents: dict[str, AgentRegistry] = {}
    for index, key in enumerate(keys):
        agent = AgentRegistry(
            tenant_id=tenant_id,
            agent_key=key,
            display_name=f"{key} Agent",
            duty_prompt=f"{key} duty prompt",
            supported_intents=["CAMPUS_RAG"],
            tool_whitelist=["kb_search"],
            model_type="CHAT",
            enabled=True,
            sort_order=index,
        )
        session.add(agent)
        agents[key] = agent
    await session.commit()
    for agent in agents.values():
        await session.refresh(agent)
    return agents


def _make_run_log(
    tenant_id: uuid.UUID,
    *,
    agent_keys: list[str],
    status: str = "SUCCESS",
    created_at: datetime | None = None,
    route_decision: str = "CAMPUS_RAG",
) -> AgentRunLog:
    return AgentRunLog(
        tenant_id=tenant_id,
        task_id=uuid.uuid4(),
        route_decision=route_decision,
        agents_involved=agent_keys,
        execution_mode="SEQUENTIAL" if len(agent_keys) > 1 else "SINGLE",
        duration_ms=42,
        status=status,
        result_summary="摘要",
        created_at=created_at or datetime.now(UTC),
    )


async def test_list_agents_sorted_and_filtered(client, db_session):
    agents = await _seed_agents(db_session)
    agents["master"].enabled = False
    await db_session.commit()
    _, headers = await admin_headers(db_session)

    resp = await client.get("/api/v1/admin/agents", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["code"] == "OK"
    assert body["request_id"]
    assert resp.headers["X-Request-ID"] == body["request_id"]
    data = body["data"]
    assert [item["agent_key"] for item in data] == [agents[key].agent_key for key in BUILTIN_KEYS]
    assert set(data[0]) == AGENT_FIELDS
    assert all(item["is_builtin"] is True for item in data)

    resp = await client.get(
        "/api/v1/admin/agents", params={"enabled": "true"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    assert {item["agent_key"] for item in resp.json()["data"]} == set(BUILTIN_KEYS) - {"master"}


async def test_create_agent_audited_and_duplicate_conflict(client, db_session):
    _, headers = await admin_headers(db_session)
    payload = {
        "agent_key": "career",
        "display_name": "Career Agent",
        "duty_prompt": "职业发展咨询",
        "supported_intents": ["CAREER"],
        "tool_whitelist": ["kb_search"],
    }
    resp = await client.post("/api/v1/admin/agents", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    data = resp.json()["data"]
    assert set(data) == AGENT_FIELDS
    assert data["agent_key"] == "career"
    assert data["model_type"] == "CHAT"
    assert data["sort_order"] == 0
    assert data["enabled"] is True
    assert data["is_builtin"] is False

    audits = (
        await db_session.execute(select(AuditLog).where(AuditLog.action == "AGENT_CREATE"))
    ).scalars().all()
    assert len(audits) == 1
    assert audits[0].target_id == data["id"]
    assert audits[0].detail["agent_key"] == "career"

    resp = await client.post("/api/v1/admin/agents", json=payload, headers=headers)
    assert resp.status_code == 400, resp.text
    assert resp.json()["code"] == "BAD_REQUEST"


async def test_update_agent_audited_and_cross_tenant_404(client, db_session):
    await _seed_agents(db_session)
    _, headers = await admin_headers(db_session)
    academic = (
        await db_session.execute(
            select(AgentRegistry).where(AgentRegistry.agent_key == "academic")
        )
    ).scalar_one()

    resp = await client.patch(
        f"/api/v1/admin/agents/{academic.id}",
        json={
            "display_name": "教务 Agent（更新）",
            "supported_intents": ["ACADEMIC", "SERVICE_GUIDE"],
            "sort_order": 9,
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["display_name"] == "教务 Agent（更新）"
    assert data["supported_intents"] == ["ACADEMIC", "SERVICE_GUIDE"]
    assert data["sort_order"] == 9
    assert data["is_builtin"] is True

    audit = (
        await db_session.execute(select(AuditLog).where(AuditLog.action == "AGENT_UPDATE"))
    ).scalar_one()
    assert audit.target_id == str(academic.id)
    assert set(audit.detail["fields"]) == {"display_name", "supported_intents", "sort_order"}

    other = Tenant(
        code="other",
        name="其他租户",
        ticket_disclaimer="其他租户免责声明",
        suggested_questions=[],
    )
    db_session.add(other)
    await db_session.flush()
    foreign = AgentRegistry(
        tenant_id=other.id,
        agent_key="foreign",
        display_name="Foreign",
        duty_prompt="duty",
        supported_intents=[],
        tool_whitelist=[],
    )
    db_session.add(foreign)
    await db_session.commit()

    resp = await client.patch(
        f"/api/v1/admin/agents/{foreign.id}",
        json={"display_name": "x"},
        headers=headers,
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["code"] == "NOT_FOUND"

    resp = await client.get(f"/api/v1/admin/agents/{foreign.id}/logs", headers=headers)
    assert resp.status_code == 404, resp.text


async def test_delete_builtin_protected_and_custom_deletable(client, db_session):
    agents = await _seed_agents(db_session, keys=BUILTIN_KEYS + ("temporary",))
    _, headers = await admin_headers(db_session)

    resp = await client.delete(
        f"/api/v1/admin/agents/{agents['campus_qa'].id}", headers=headers
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["code"] == "BUILTIN_AGENT_PROTECTED"
    still_there = (
        await db_session.execute(
            select(AgentRegistry).where(AgentRegistry.id == agents["campus_qa"].id)
        )
    ).scalar_one_or_none()
    assert still_there is not None
    audits = (
        await db_session.execute(select(AuditLog).where(AuditLog.action == "AGENT_DELETE"))
    ).scalars().all()
    assert audits == []

    resp = await client.delete(
        f"/api/v1/admin/agents/{agents['temporary'].id}", headers=headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"] is None
    gone = (
        await db_session.execute(
            select(AgentRegistry).where(AgentRegistry.id == agents["temporary"].id)
        )
    ).scalar_one_or_none()
    assert gone is None
    audit = (
        await db_session.execute(select(AuditLog).where(AuditLog.action == "AGENT_DELETE"))
    ).scalar_one()
    assert audit.target_id == str(agents["temporary"].id)


async def test_toggle_custom_and_master_protection(client, db_session):
    agents = await _seed_agents(db_session)
    _, headers = await admin_headers(db_session)

    resp = await client.post(
        f"/api/v1/admin/agents/{agents['campus_life'].id}/toggle",
        json={"enabled": False},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["enabled"] is False
    audit = (
        await db_session.execute(select(AuditLog).where(AuditLog.action == "AGENT_TOGGLE"))
    ).scalar_one()
    assert audit.detail == {"agent_key": "campus_life", "enabled": False}

    resp = await client.post(
        f"/api/v1/admin/agents/{agents['master'].id}/toggle",
        json={"enabled": False},
        headers=headers,
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["code"] == "BAD_REQUEST"
    await db_session.refresh(agents["master"])
    assert agents["master"].enabled is True


async def test_agent_connectivity_probe_shape(client, db_session, monkeypatch, llm_http_mock):
    agents = await _seed_agents(db_session)
    _, headers = await admin_headers(db_session)
    # /test 为真实探测（P1-04）：先补齐「模型存在+启用+endpoint 可达」的前置条件
    monkeypatch.setenv("NET_GUARD_ALLOW_HOSTS", "127.0.0.1")
    plain_key = "sk-admin-probe"
    db_session.add(
        AiModelConfig(
            tenant_id=await _tenant_id(db_session),
            name="admin-probe",
            model_type="CHAT",
            provider="openai_compatible",
            base_url=llm_http_mock["base"],
            model_name="probe-model",
            encrypted_api_key=encrypt_api_key(plain_key),
            api_key_preview=mask_api_key(plain_key),
            priority_role="PRIMARY",
        )
    )
    await db_session.commit()

    resp = await client.post(
        f"/api/v1/admin/agents/{agents['service'].id}/test", headers=headers
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert set(data) == {"success", "latency_ms", "message"}
    assert data["success"] is True
    assert isinstance(data["latency_ms"], int)

    agents["service"].enabled = False
    await db_session.commit()
    resp = await client.post(
        f"/api/v1/admin/agents/{agents['service'].id}/test", headers=headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["success"] is False


async def test_agent_logs_pagination_filter_and_read_only(client, db_session):
    agents = await _seed_agents(db_session)
    tenant_id = await _tenant_id(db_session)
    base = datetime.now(UTC)
    db_session.add_all(
        [
            _make_run_log(tenant_id, agent_keys=["master", "campus_qa"], created_at=base),
            _make_run_log(
                tenant_id,
                agent_keys=["campus_qa"],
                status="PARTIAL",
                created_at=base + timedelta(seconds=1),
            ),
            _make_run_log(
                tenant_id,
                agent_keys=["academic"],
                status="FAILED",
                created_at=base + timedelta(seconds=2),
            ),
        ]
    )
    await db_session.commit()
    _, headers = await admin_headers(db_session)

    resp = await client.get(
        f"/api/v1/admin/agents/{agents['campus_qa'].id}/logs",
        params={"page": 1, "page_size": 1, "status": "SUCCESS"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    page = resp.json()["data"]
    assert set(page) == {"items", "total", "page", "page_size"}
    assert page["total"] == 1
    assert len(page["items"]) == 1
    assert set(page["items"][0]) == LOG_FIELDS
    assert page["items"][0]["status"] == "SUCCESS"

    resp = await client.delete(
        f"/api/v1/admin/agents/{agents['campus_qa'].id}/logs", headers=headers
    )
    assert resp.status_code in (404, 405), resp.text


async def test_global_agent_runs_filters(client, db_session):
    await _seed_agents(db_session)
    tenant_id = await _tenant_id(db_session)
    base = datetime.now(UTC) - timedelta(hours=2)
    db_session.add_all(
        [
            _make_run_log(tenant_id, agent_keys=["master", "academic"], created_at=base),
            _make_run_log(
                tenant_id,
                agent_keys=["service"],
                status="PARTIAL",
                created_at=base + timedelta(minutes=30),
            ),
            _make_run_log(
                tenant_id,
                agent_keys=["campus_life"],
                status="FAILED",
                created_at=base + timedelta(minutes=60),
            ),
        ]
    )
    await db_session.commit()
    _, headers = await admin_headers(db_session)

    resp = await client.get(
        "/api/v1/admin/agent-runs", params={"page": 1, "page_size": 20}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["total"] == 3

    resp = await client.get(
        "/api/v1/admin/agent-runs",
        params={"agent_key": "academic", "status": "SUCCESS"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    page = resp.json()["data"]
    assert page["total"] == 1
    assert page["items"][0]["agents_involved"] == ["master", "academic"]

    resp = await client.get(
        "/api/v1/admin/agent-runs",
        params={
            "from": (base + timedelta(minutes=15)).isoformat(),
            "to": (base + timedelta(minutes=45)).isoformat(),
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    page = resp.json()["data"]
    assert page["total"] == 1
    assert page["items"][0]["status"] == "PARTIAL"


async def test_non_admin_forbidden(client, db_session):
    student = await insert_user(db_session, email="student@test.edu", role="STUDENT")
    token = create_access_token(
        user_id=str(student.id), role="STUDENT", tenant_id=str(student.tenant_id)
    )
    headers = {"Authorization": f"Bearer {token}"}

    resp = await client.get("/api/v1/admin/agents", headers=headers)
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "FORBIDDEN"