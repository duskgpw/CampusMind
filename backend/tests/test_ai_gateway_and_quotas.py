"""AI 网关与配额测试（R11）：主备容灾与双流水、配额拦截与豁免、密钥脱敏、embeddings 分批。"""

import pytest
from sqlalchemy import select

from app.common.exceptions import (
    AiProviderUnavailableError,
    QuotaExceededError,
    RateLimitedError,
)
from app.core.redis import get_redis
from app.core.security import encrypt_api_key, mask_api_key
from app.models import AiModelConfig, AiUsageLog, Tenant
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.quotas.service import QuotaService
from tests.conftest import (
    admin_headers,
    insert_user,
    seed_quota_policy,
    shanghai_today,
)

pytestmark = pytest.mark.anyio


async def _get_tenant_id(db_session) -> str:
    tenant = (
        await db_session.execute(select(Tenant).where(Tenant.code == "ynufe"))
    ).scalar_one()
    return str(tenant.id)


async def _insert_model(db_session, tenant_id, *, role, model_type, base_url, model_name):
    plain_key = f"sk-{model_name}-secret"
    config = AiModelConfig(
        tenant_id=tenant_id,
        name=f"{model_name}-{role}",
        model_type=model_type,
        provider="openai_compatible",
        base_url=base_url,
        model_name=model_name,
        encrypted_api_key=encrypt_api_key(plain_key),
        api_key_preview=mask_api_key(plain_key),
        priority_role=role,
    )
    db_session.add(config)
    await db_session.commit()
    await db_session.refresh(config)
    return config


# ---------- 主备容灾（真实 httpx 请求打到 uvicorn mock server） ----------


async def test_primary_503_failover_to_backup(db_session, llm_http_mock):
    tenant_id = await _get_tenant_id(db_session)
    user = await insert_user(db_session, email="failover@test.edu", role="STUDENT")
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url=f"{llm_http_mock['base']}/fail/v1", model_name="primary-mock",
    )
    await _insert_model(
        db_session, tenant_id, role="BACKUP", model_type="CHAT",
        base_url=f"{llm_http_mock['base']}/ok/v1", model_name="backup-mock",
    )

    # C-LLM-GATEWAY@1 澄清段：__init__ 可选 user_id/conversation_id 参数
    gateway = LLMGateway(db_session, tenant_id, user_id=str(user.id), conversation_id=None)
    result = await gateway.chat_completion(
        messages=[{"role": "user", "content": "你好"}]
    )
    assert result.is_fallback is True
    assert "备用模型" in result.content

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert {log.status for log in logs} == {"FAILED", "SUCCESS"}
    assert llm_http_mock["state"]["fail_chat_calls"] >= 1
    success_logs = [log for log in logs if log.status == "SUCCESS"]
    assert success_logs
    assert all(log.is_fallback for log in success_logs)


async def test_missing_model_config_raises_provider_unavailable(db_session):
    tenant_id = await _get_tenant_id(db_session)
    with pytest.raises(AiProviderUnavailableError):
        await LLMGateway(db_session, tenant_id).chat_completion(
            messages=[{"role": "user", "content": "hi"}]
        )


async def test_embeddings_batched_by_env_limit(db_session, llm_http_mock):
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="EMBEDDING",
        base_url=f"{llm_http_mock['base']}/ok/v1", model_name="embedding-mock",
    )
    texts = [f"待向量化句子{i}" for i in range(25)]
    vectors = await LLMGateway(db_session, tenant_id).create_embeddings(texts)
    assert len(vectors) == 25
    # EMBEDDING_BATCH_SIZE 默认 10：3 次上游请求，批大小 10/10/5
    assert llm_http_mock["embed_calls"] == [10, 10, 5]


# ---------- 配额拦截与豁免（C-QUOTA-SVC@1） ----------


async def test_daily_quota_blocks_after_limit(db_session, clean_env):
    tenant_id = await _get_tenant_id(db_session)
    user = await insert_user(db_session, email="quota@test.edu", role="STUDENT")
    await seed_quota_policy(db_session, role="STUDENT", daily=1)
    db_session.add(
        AiUsageLog(
            tenant_id=tenant_id,
            user_id=user.id,
            usage_date=shanghai_today(),
            usage_type="CHAT",
            provider="test",
            model_name="test-model",
            is_fallback=False,
            status="SUCCESS",
        )
    )
    await db_session.commit()

    service = QuotaService(db_session, get_redis(), tenant_id)
    with pytest.raises(QuotaExceededError):
        await service.enforce_daily_quota(user=user)


async def test_missing_policy_blocks_student(db_session, clean_env):
    user = await insert_user(db_session, email="nopolicy@test.edu", role="STUDENT")
    service = QuotaService(db_session, get_redis(), str(user.tenant_id))
    with pytest.raises(QuotaExceededError):
        await service.enforce_daily_quota(user=user)


async def test_admin_exempt_from_daily_quota(db_session, clean_env):
    admin_user = await insert_user(db_session, email="adminq@test.edu", role="ADMIN")
    service = QuotaService(db_session, get_redis(), str(admin_user.tenant_id))
    await service.enforce_daily_quota(user=admin_user)  # 不抛 = 豁免

    summary = await service.quota_summary(user=admin_user)
    assert summary["is_unlimited"] is True
    assert summary["remaining_today"] is None


async def test_minute_rate_limit(db_session, clean_env):
    user = await insert_user(db_session, email="rate@test.edu", role="STUDENT")
    await seed_quota_policy(db_session, role="STUDENT", rate=1)
    service = QuotaService(db_session, get_redis(), str(user.tenant_id))

    await service.enforce_minute_rate(user=user)
    with pytest.raises(RateLimitedError):
        await service.enforce_minute_rate(user=user)


async def test_quota_summary_shape(db_session, clean_env):
    user = await insert_user(db_session, email="summary@test.edu", role="STUDENT")
    await seed_quota_policy(db_session, role="STUDENT", daily=30)
    service = QuotaService(db_session, get_redis(), str(user.tenant_id))

    summary = await service.quota_summary(user=user)
    assert summary["role"] == "STUDENT"
    assert summary["daily_limit"] == 30
    assert summary["used_today"] == 0
    assert summary["remaining_today"] == 30
    assert summary["is_unlimited"] is False
    assert summary["reset_at"]


# ---------- 模型密钥脱敏（HTTP 级） ----------


async def test_admin_models_never_expose_plain_key(client, db_session):
    _, admin_h = await admin_headers(db_session)
    create_resp = await client.post(
        "/api/v1/admin/ai-models",
        json={
            "name": "主力模型",
            "model_type": "CHAT",
            "provider": "openai_compatible",
            "base_url": "https://api.test/v1",
            "model_name": "test-chat",
            "api_key": "sk-plain-secret-987654",
            "priority_role": "PRIMARY",
            "temperature": 0.3,
            "max_tokens": 2048,
            "input_price_per_1k": 0,
            "output_price_per_1k": 0,
        },
        headers=admin_h,
    )
    assert create_resp.status_code in (200, 201), create_resp.text

    listed = await client.get("/api/v1/admin/ai-models", headers=admin_h)
    assert listed.status_code == 200
    assert "sk-plain-secret-987654" not in listed.text
    assert "****" in listed.text