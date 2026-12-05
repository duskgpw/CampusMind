"""手册 §10.6 五案例端到端验证（S6-D）。

覆盖五类用户问题经真实 HTTP/SSE 链路的路由与多 Agent 编排：
- 基础校情 → campus_qa（SINGLE）
- 选课规则 → academic（SINGLE）
- 宿舍/食堂/网络 → campus_life（SINGLE）
- 办事流程 → service（SINGLE）
- 复合问题 → academic + service（SEQUENTIAL）

每例断言 SSE ``meta.agents``、``done.agents_involved`` 以及 ``agent_run_logs``
落库字段（agents_involved / execution_mode / status / route_decision）。
"""

import json
import uuid

import pytest
from sqlalchemy import select

from app.models import Tenant
from app.modules.chat.agent_models import AgentRegistry, AgentRunLog
from app.modules.chat.agents.registry import AgentRegistryService
from tests.conftest import login_headers, register_user, seed_quota_policy

pytestmark = pytest.mark.anyio

_AGENT_SEEDS = [
    (
        "master", "Master Agent", 0,
        ["CAMPUS_RAG", "GENERAL_CAMPUS", "ACADEMIC", "CAMPUS_LIFE", "SERVICE_GUIDE",
         "HYBRID", "GENERAL", "OUT_OF_SCOPE_PRIVATE"],
    ),
    ("campus_qa", "Campus QA Agent", 1, ["CAMPUS_RAG", "GENERAL_CAMPUS"]),
    ("academic", "Academic Agent", 2, ["ACADEMIC"]),
    ("campus_life", "Campus Life Agent", 3, ["CAMPUS_LIFE"]),
    ("service", "Service Agent", 4, ["SERVICE_GUIDE"]),
]


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        name = None
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:"):].strip())
        payload: dict = {}
        if data_lines:
            try:
                payload = json.loads("\n".join(data_lines))
            except json.JSONDecodeError:
                payload = {"raw": "\n".join(data_lines)}
        events.append((name or "message", payload))
    return events


async def _tenant_id(session):
    tenant = (
        await session.execute(select(Tenant).where(Tenant.code == "ynufe"))
    ).scalar_one()
    return tenant.id


async def _seed_agents(session):
    tenant_id = await _tenant_id(session)
    for key, name, order, intents in _AGENT_SEEDS:
        session.add(
            AgentRegistry(
                tenant_id=tenant_id,
                agent_key=key,
                display_name=name,
                duty_prompt=f"{name} duty prompt",
                supported_intents=intents,
                tool_whitelist=[],
                model_type="CHAT",
                enabled=True,
                sort_order=order,
            )
        )
    await session.commit()
    await AgentRegistryService(session, str(tenant_id)).invalidate_cache()
    return tenant_id


async def _student_with_conversation(client, session, *, email: str):
    await seed_quota_policy(session, role="STUDENT")
    await register_user(client, email)
    headers = await login_headers(client, email)
    resp = await client.post(
        "/api/v1/conversations", json={"title": "五案例"}, headers=headers
    )
    assert resp.status_code in (200, 201), resp.text
    return headers, resp.json()["data"]


# (问题, 期望意图, 期望参与 Agent, 期望执行模式)
_CASES = [
    ("基础校情", "云南财经大学有哪些校区", "CAMPUS_RAG", ["campus_qa"], "SINGLE"),
    ("选课规则", "选课有什么规则", "ACADEMIC", ["academic"], "SINGLE"),
    ("校园生活", "宿舍热水供应时间是几点", "CAMPUS_LIFE", ["campus_life"], "SINGLE"),
    ("办事流程", "补办学生证需要什么材料", "SERVICE_GUIDE", ["service"], "SINGLE"),
    (
        "复合问题",
        "选课流程需要准备什么材料",
        "SERVICE_GUIDE",
        ["academic", "service"],
        "SEQUENTIAL",
    ),
]


@pytest.mark.parametrize(
    ("case_name", "question", "intent_type", "expected_agents", "expected_mode"),
    _CASES,
    ids=[c[0] for c in _CASES],
)
async def test_manual_case_routing_and_run_log(
    client, db_session, mock_llm,
    case_name, question, intent_type, expected_agents, expected_mode,
):
    tenant_id = await _seed_agents(db_session)
    headers, conversation = await _student_with_conversation(
        client, db_session, email=f"case-{uuid.uuid4().hex[:8]}@test.edu"
    )

    resp = await client.post(
        f"/api/v1/conversations/{conversation['id']}/messages",
        json={"content": question, "stream": True},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text

    events = _parse_sse(resp.text)
    names = [name for name, _ in events]
    assert names[0] == "meta" and names[-1] == "done", names
    assert "error" not in names, dict(events).get("error")

    meta = dict(events)["meta"]
    done = dict(events)["done"]
    assert meta["intent_type"] == intent_type
    assert meta["agents"] == expected_agents
    assert done["agents_involved"] == expected_agents

    log = (
        await db_session.execute(
            select(AgentRunLog).where(AgentRunLog.tenant_id == tenant_id)
        )
    ).scalars().all()[-1]
    assert log.route_decision == intent_type
    assert log.agents_involved == expected_agents
    assert log.execution_mode == expected_mode
    assert log.status == "SUCCESS"