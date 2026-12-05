"""阶段 7 Step1 并发/安全冒烟用例（Q7-B，无需真实模型 Key，全程 mock/离线）。

覆盖（对齐放行指令陷阱 3 与验收门槛 H-04 / RBAC / 单号唯一）：
1. 10 个**独立**学生账号并发浏览+发消息：各持独立 Token（绝不共享单 Token），
   校验零 429（防误报）与零 5xx、连接池不耗尽；
2. 单账号连发 7 次：第 7 次命中分钟限流返回 429 RATE_LIMITED；
3. RBAC：学生访问管理端接口返回 403 FORBIDDEN；
4. 跨用户会话隔离（H-04）：他人会话不可读/改/删；
5. 跨用户工单隔离：他人服务请求详情 403；
6. 服务请求单号并发唯一：并发提交全部生成唯一且合规的 SR-YYYYMMDD-NNNN。

说明：所有 LLM 上游经 conftest 的 mock_llm 打桩（零网络），无需 DeepSeek/百炼真实 Key。
"""

import asyncio
import re

import pytest

from tests.conftest import (
    login_headers,
    register_user,
    seed_quota_policy,
)

pytestmark = pytest.mark.anyio

_MSG = {"content": "补办学生证需要什么材料？", "stream": False}
_TICKET_CATEGORY = "设施反馈"
_TICKET_DESC = "教室投影仪无法开机，影响教学，请尽快安排处理。"


def _codes_of(resp):
    try:
        return resp.json().get("code")
    except Exception:
        return None


async def test_single_account_seventh_request_rate_limited(client, db_session, mock_llm):
    """单账号 1 分钟内连发 7 次（限流阈值 6），第 7 次必须 429 RATE_LIMITED。"""
    await seed_quota_policy(db_session, role="STUDENT", daily=30, rate=6)
    await register_user(client, "q7_ratelimit@test.edu")
    headers = await login_headers(client, "q7_ratelimit@test.edu")
    conv = (
        await client.post(
            "/api/v1/conversations", json={"title": "限流用例"}, headers=headers
        )
    ).json()["data"]

    statuses = []
    seventh_code = None
    for _ in range(7):
        resp = await client.post(
            f"/api/v1/conversations/{conv['id']}/messages", json=_MSG, headers=headers
        )
        statuses.append(resp.status_code)
        if len(statuses) == 7:
            seventh_code = _codes_of(resp)

    assert statuses[:6] == [200] * 6, statuses
    assert statuses[6] == 429, statuses
    assert seventh_code == "RATE_LIMITED", seventh_code


async def test_ten_independent_accounts_concurrent_no_429_no_5xx(
    client, db_session, mock_llm
):
    """10 个独立账号（各持独立 Token）并发浏览+各发 1 条消息：全 200、零 429、零 5xx。"""
    await seed_quota_policy(db_session, role="STUDENT", daily=30, rate=6)

    accounts = []
    for index in range(10):
        email = f"q7_concurrent_{index}@test.edu"
        await register_user(client, email)
        headers = await login_headers(client, email)
        conv = (
            await client.post(
                "/api/v1/conversations",
                json={"title": f"并发会话-{index}"},
                headers=headers,
            )
        ).json()["data"]
        accounts.append((headers, conv["id"]))

    tokens = [headers["Authorization"] for headers, _ in accounts]
    assert len(set(tokens)) == 10, "10 个账号必须各自持有独立 Token，禁止共享"

    async def _one(headers: dict, conversation_id: str) -> list[int]:
        browse_conversations = await client.get(
            "/api/v1/conversations", headers=headers
        )
        browse_quota = await client.get("/api/v1/quotas/me", headers=headers)
        send = await client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json=_MSG,
            headers=headers,
        )
        return [
            browse_conversations.status_code,
            browse_quota.status_code,
            send.status_code,
        ]

    results = await asyncio.gather(*[_one(h, c) for h, c in accounts])
    flat = [status for row in results for status in row]

    assert all(status == 200 for status in flat), flat
    assert 429 not in flat, f"10 个独立账号并发不应触发 429：{flat}"
    assert all(status < 500 for status in flat), f"并发不应出现 5xx：{flat}"


async def test_rbac_student_forbidden_on_admin_route(client):
    """学生访问管理端用户列表：403 FORBIDDEN。"""
    await register_user(client, "q7_rbac_student@test.edu")
    headers = await login_headers(client, "q7_rbac_student@test.edu")
    resp = await client.get("/api/v1/admin/users", headers=headers)
    assert resp.status_code == 403, resp.text
    assert _codes_of(resp) == "FORBIDDEN"


async def test_cross_user_conversation_isolation(client):
    """H-04：用户 B 不能读取/重命名/删除用户 A 的会话；A 本人可正常读取。"""
    await register_user(client, "q7_conv_a@test.edu")
    headers_a = await login_headers(client, "q7_conv_a@test.edu")
    await register_user(client, "q7_conv_b@test.edu")
    headers_b = await login_headers(client, "q7_conv_b@test.edu")

    conv = (
        await client.post(
            "/api/v1/conversations", json={"title": "A 的私有会话"}, headers=headers_a
        )
    ).json()["data"]
    base = f"/api/v1/conversations/{conv['id']}"

    assert (await client.get(base, headers=headers_b)).status_code in (403, 404)
    assert (
        await client.patch(base, json={"title": "越权改名"}, headers=headers_b)
    ).status_code in (403, 404)
    assert (await client.delete(base, headers=headers_b)).status_code in (403, 404)

    assert (await client.get(base, headers=headers_a)).status_code == 200


async def test_cross_user_ticket_isolation(client):
    """H-04：用户 B 不能查看用户 A 提交的服务请求详情（403）。"""
    await register_user(client, "q7_ticket_a@test.edu")
    headers_a = await login_headers(client, "q7_ticket_a@test.edu")
    await register_user(client, "q7_ticket_b@test.edu")
    headers_b = await login_headers(client, "q7_ticket_b@test.edu")

    created = await client.post(
        "/api/v1/service-requests",
        json={"category": _TICKET_CATEGORY, "title": "投影仪故障报修", "description": _TICKET_DESC},
        headers=headers_a,
    )
    assert created.status_code in (200, 201), created.text
    ticket_id = created.json()["data"]["id"]

    resp = await client.get(
        f"/api/v1/service-requests/{ticket_id}", headers=headers_b
    )
    assert resp.status_code == 403, resp.text


async def test_ticket_unique_number_under_concurrency(client):
    """并发提交 8 张服务请求：单号全部唯一、格式合规（SR-YYYYMMDD-NNNN）。"""
    await register_user(client, "q7_ticket_concurrent@test.edu")
    headers = await login_headers(client, "q7_ticket_concurrent@test.edu")

    async def _submit(index: int):
        return await client.post(
            "/api/v1/service-requests",
            json={
                "category": _TICKET_CATEGORY,
                "title": f"并发报修-{index}",
                "description": _TICKET_DESC,
            },
            headers=headers,
        )

    responses = await asyncio.gather(*[_submit(i) for i in range(8)])
    request_nos = []
    for resp in responses:
        assert resp.status_code in (200, 201), resp.text
        request_no = resp.json()["data"]["request_no"]
        assert re.fullmatch(r"SR-\d{8}-\d{4}", request_no), request_no
        request_nos.append(request_no)

    assert len(set(request_nos)) == len(request_nos), f"单号重复：{request_nos}"