"""V11-P0-08 T1：C-API-USAGE-STATS@1 用量统计（REQ-API-STATS-01）。

覆盖：totals/by_model/by_day/by_usage_type 聚合口径、`cost_cents` 精度、
租户隔离、created_at 窗口、days 1..90 越界 400、非 ADMIN 403。
"""

import uuid as uuid_module
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import AiUsageLog, Tenant
from tests.conftest import (
    TEST_TENANT_CODE,
    admin_headers,
    login_headers,
    register_user,
    shanghai_today,
)

pytestmark = pytest.mark.anyio

STATS_URL = "/api/v1/admin/ai-usage/stats"


async def _tenant_id(session) -> uuid_module.UUID:
    tenant = (
        await session.execute(select(Tenant).where(Tenant.code == TEST_TENANT_CODE))
    ).scalar_one()
    return tenant.id


def _log(
    tenant_id,
    *,
    model_name: str = "model-a",
    usage_type: str = "CHAT",
    status: str = "SUCCESS",
    usage_date=None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    estimated_cost: str = "0",
    created_at=None,
) -> AiUsageLog:
    return AiUsageLog(
        tenant_id=tenant_id,
        usage_date=usage_date or shanghai_today(),
        usage_type=usage_type,
        provider="test",
        model_name=model_name,
        is_fallback=False,
        status=status,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        estimated_cost=Decimal(estimated_cost),
        **({"created_at": created_at} if created_at is not None else {}),
    )


async def test_stats_aggregates_totals_by_model_day_and_type(db_session, client):
    _, headers = await admin_headers(db_session)
    tenant_id = await _tenant_id(db_session)
    today = shanghai_today()
    db_session.add_all(
        [
            _log(
                tenant_id,
                model_name="model-a",
                usage_date=today - timedelta(days=1),
                prompt_tokens=100,
                completion_tokens=50,
                estimated_cost="0.073456",
            ),
            _log(
                tenant_id,
                model_name="model-a",
                usage_date=today - timedelta(days=1),
                prompt_tokens=200,
                completion_tokens=100,
                estimated_cost="0.100000",
            ),
            _log(
                tenant_id,
                model_name="model-b",
                usage_type="EMBEDDING",
                usage_date=today - timedelta(days=2),
                prompt_tokens=300,
                completion_tokens=0,
                estimated_cost="0.026544",
            ),
            _log(
                tenant_id,
                model_name="model-a",
                usage_date=today - timedelta(days=2),
                status="FAILED",
            ),
            _log(tenant_id, model_name="model-c", status="FAILED"),
        ]
    )
    await db_session.commit()

    resp = await client.get(STATS_URL, params={"days": 7}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["code"] == "OK"
    data = body["data"]

    assert data["range"] == {
        "start": (today - timedelta(days=7)).isoformat(),
        "end": today.isoformat(),
        "days": 7,
    }
    assert data["totals"] == {
        "requests": 5,
        "success": 3,
        "failed": 2,
        "prompt_tokens": 600,
        "completion_tokens": 150,
        "cost_cents": 20,  # 0.073456 + 0.100000 + 0.026544 = 0.200000 元
    }

    # requests 降序：model-a(3) → model-b(1) → model-c(1)，同值按名称升序
    assert [(m["model_name"], m["requests"], m["success"], m["failed"])
            for m in data["by_model"]] == [
        ("model-a", 3, 2, 1),
        ("model-b", 1, 1, 0),
        ("model-c", 1, 0, 1),
    ]
    assert data["by_model"][0]["prompt_tokens"] == 300
    assert data["by_model"][0]["completion_tokens"] == 150
    assert data["by_model"][0]["cost_cents"] == 17  # 17.3456 分 → 17
    assert data["by_model"][1]["cost_cents"] == 3  # 2.6544 分 → 3
    assert data["by_model"][2]["cost_cents"] == 0

    # by_day 按 usage_date 升序，缺失日不补零
    assert data["by_day"] == [
        {
            "usage_date": (today - timedelta(days=2)).isoformat(),
            "requests": 2,
            "success": 1,
            "failed": 1,
            "prompt_tokens": 300,
            "completion_tokens": 0,
            "cost_cents": 3,
        },
        {
            "usage_date": (today - timedelta(days=1)).isoformat(),
            "requests": 2,
            "success": 2,
            "failed": 0,
            "prompt_tokens": 300,
            "completion_tokens": 150,
            "cost_cents": 17,
        },
        {
            "usage_date": today.isoformat(),
            "requests": 1,
            "success": 0,
            "failed": 1,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cost_cents": 0,
        },
    ]

    assert [(t["usage_type"], t["requests"]) for t in data["by_usage_type"]] == [
        ("CHAT", 4),
        ("EMBEDDING", 1),
    ]


async def test_stats_cost_cents_rounds_summed_decimal(db_session, client):
    _, headers = await admin_headers(db_session)
    tenant_id = await _tenant_id(db_session)
    db_session.add_all(
        [
            _log(tenant_id, estimated_cost="1.234566"),
            _log(tenant_id, estimated_cost="0.000006"),
        ]
    )
    await db_session.commit()

    resp = await client.get(STATS_URL, params={"days": 7}, headers=headers)
    assert resp.status_code == 200, resp.text
    # 1.234572 元 = 123.4572 分 → round → 123
    assert resp.json()["data"]["totals"]["cost_cents"] == 123


async def test_stats_tenant_isolation_and_window(db_session, client):
    _, headers = await admin_headers(db_session)
    tenant_id = await _tenant_id(db_session)
    other_tenant = Tenant(code="other-univ", name="另一所大学", ticket_disclaimer="x",
                          suggested_questions=[])
    db_session.add(other_tenant)
    await db_session.flush()

    db_session.add_all(
        [
            _log(tenant_id, prompt_tokens=10, estimated_cost="0.010000"),
            _log(other_tenant.id, prompt_tokens=999, estimated_cost="9.990000"),
            # 窗口外：created_at 早于 now - 7d
            _log(
                tenant_id,
                prompt_tokens=500,
                estimated_cost="5.000000",
                created_at=datetime.now(UTC) - timedelta(days=30),
            ),
        ]
    )
    await db_session.commit()

    resp = await client.get(STATS_URL, params={"days": 7}, headers=headers)
    assert resp.status_code == 200, resp.text
    totals = resp.json()["data"]["totals"]
    assert totals["requests"] == 1
    assert totals["prompt_tokens"] == 10
    assert totals["cost_cents"] == 1


async def test_stats_empty_returns_zero_totals(db_session, client):
    _, headers = await admin_headers(db_session)
    resp = await client.get(STATS_URL, headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["range"]["days"] == 7
    assert data["totals"] == {
        "requests": 0,
        "success": 0,
        "failed": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "cost_cents": 0,
    }
    assert data["by_model"] == []
    assert data["by_day"] == []
    assert data["by_usage_type"] == []


@pytest.mark.parametrize("days", [0, 91, -1])
async def test_stats_rejects_out_of_range_days(db_session, client, days):
    _, headers = await admin_headers(db_session)
    resp = await client.get(STATS_URL, params={"days": days}, headers=headers)
    assert resp.status_code == 400, resp.text
    assert resp.json()["code"] == "BAD_REQUEST"


@pytest.mark.parametrize("days", [1, 90])
async def test_stats_accepts_boundary_days(db_session, client, days):
    _, headers = await admin_headers(db_session)
    resp = await client.get(STATS_URL, params={"days": days}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["range"]["days"] == days


async def test_stats_forbidden_for_non_admin(db_session, client):
    await register_user(client, "student-stats@test.edu")
    headers = await login_headers(client, "student-stats@test.edu")
    resp = await client.get(STATS_URL, headers=headers)
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "FORBIDDEN"