"""AI 网关与配额测试（R11）：主备容灾与双流水、配额拦截与豁免、密钥脱敏、embeddings 分批。

S5-A 增补：SSRF 四路径连接前防护（回环/私网/链路本地/元数据/容器主机拒绝）与流式状态机修正
（首个非空正文 8s 首包、30s 共享总预算、已出正文后不再切备用）。
"""

import asyncio
import time

import pytest
from sqlalchemy import select

from app.common.exceptions import (
    AiProviderUnavailableError,
    QuotaExceededError,
    RateLimitedError,
)
from app.core.net_guard import UnsafeUrlError, validate_base_url_literal
from app.core.redis import get_redis
from app.core.security import encrypt_api_key, mask_api_key
from app.models import AiModelConfig, AiUsageLog, Tenant
from app.modules.ai_gateway import gateway as gateway_module
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.ai_gateway.service import AiModelConfigService
from app.modules.quotas.service import QuotaService
from tests.conftest import (
    admin_headers,
    insert_user,
    seed_quota_policy,
    shanghai_today,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def loopback_egress_allowed(monkeypatch):
    """仅测试用：放行 127.0.0.1 mock 上游（生产忽略该变量，回环/私网仍被阻断）。"""
    monkeypatch.setenv("NET_GUARD_ALLOW_HOSTS", "127.0.0.1")
    from app.core.config import settings as app_settings

    monkeypatch.setattr(app_settings, "ENV", "dev", raising=False)
    yield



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


async def test_primary_503_failover_to_backup(db_session, llm_http_mock, loopback_egress_allowed):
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


async def test_embeddings_batched_by_env_limit(db_session, llm_http_mock, loopback_egress_allowed):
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

# ---------- SSRF 统一出站防护（S5-A） ----------


@pytest.mark.parametrize(
    "bad_url",
    [
        "ftp://example.com/v1",  # 非 http/https 协议
        "http://127.0.0.1/v1",  # 回环
        "http://10.0.0.5/v1",  # 私网
        "http://169.254.169.254/latest/meta-data",  # 链路本地 / 元数据 IP
        "http://metadata.google.internal/v1",  # 元数据主机名
        "http://host.docker.internal/v1",  # 容器主机名
    ],
)
async def test_ssrf_guard_rejects_illegal_targets(bad_url):
    with pytest.raises(UnsafeUrlError):
        validate_base_url_literal(bad_url)


async def test_admin_create_rejects_unsafe_base_url(client, db_session):
    """入库 validator 双防线：非法出站地址在建配置阶段即被拒绝。"""
    _, admin_h = await admin_headers(db_session)
    resp = await client.post(
        "/api/v1/admin/ai-models",
        json={
            "name": "非法地址模型",
            "model_type": "CHAT",
            "provider": "openai_compatible",
            "base_url": "http://127.0.0.1/v1",
            "model_name": "evil-chat",
            "api_key": "sk-evil",
            "priority_role": "PRIMARY",
        },
        headers=admin_h,
    )
    assert resp.status_code in (400, 422), resp.text


async def test_outbound_guard_blocks_unsafe_chat_and_stream(db_session):
    """_request_chat 与 _iter_stream_deltas 连接前均断言实际目标。"""
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="http://10.0.0.5/v1", model_name="unsafe-chat",
    )
    gateway = LLMGateway(db_session, tenant_id)
    with pytest.raises(AiProviderUnavailableError):
        await gateway.chat_completion(messages=[{"role": "user", "content": "hi"}])
    with pytest.raises(AiProviderUnavailableError):
        async for _ in gateway.chat_completion_stream(messages=[{"role": "user", "content": "hi"}]):
            pass


async def test_outbound_guard_blocks_unsafe_embeddings(db_session):
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="EMBEDDING",
        base_url="http://192.168.1.10/v1", model_name="unsafe-embed",
    )
    with pytest.raises(AiProviderUnavailableError):
        await LLMGateway(db_session, tenant_id).create_embeddings(["待向量化句子"])


async def test_test_config_blocks_unsafe_target(db_session):
    """service.test_config 连接前断言实际目标（元数据地址被拦截）。"""
    tenant_id = await _get_tenant_id(db_session)
    config = await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="http://169.254.169.254/latest", model_name="meta-chat",
    )
    result = await AiModelConfigService(db_session).test_config(
        tenant_id=tenant_id, config_id=str(config.id)
    )
    assert result["success"] is False
    assert "不被允许" in result["message"] or "禁止" in result["message"]


# ---------- 流式主备切换状态机（S5-A） ----------


async def test_stream_first_packet_timeout_failover(db_session, monkeypatch):
    """首包（首个非空正文）超时且未吐正文 → 写 FAILED 后切 BACKUP，双流水 + is_fallback。"""
    monkeypatch.setattr(gateway_module, "FIRST_PACKET_TIMEOUT_SECONDS", 0.15)
    monkeypatch.setattr(gateway_module, "TOTAL_BUDGET_SECONDS", 2.0)
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="http://primary.example/v1", model_name="primary-firstpacket",
    )
    await _insert_model(
        db_session, tenant_id, role="BACKUP", model_type="CHAT",
        base_url="http://backup.example/v1", model_name="backup-firstpacket",
    )

    async def fake(self, config, messages, temperature, max_tokens):
        if config.priority_role == "PRIMARY":
            await asyncio.sleep(5)  # 超过首包 8s（此处缩放为 0.15s）→ 被取消
            yield ("never", None)
        else:
            yield ("备用正文", None)
            yield ("", {"prompt_tokens": 3, "completion_tokens": 2})

    monkeypatch.setattr(LLMGateway, "_iter_stream_deltas", fake)
    gateway = LLMGateway(db_session, tenant_id)
    collected = []
    async for chunk in gateway.chat_completion_stream(messages=[{"role": "user", "content": "你好"}]):
        collected.append(chunk)

    assert "".join(c.delta for c in collected if c.delta) == "备用正文"
    finished = [c for c in collected if c.finished]
    assert finished and finished[0].result.is_fallback is True

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 2
    failed = [log for log in logs if log.status == "FAILED"]
    success = [log for log in logs if log.status == "SUCCESS"]
    assert failed and failed[0].error_code == "FIRST_PACKET_TIMEOUT"
    assert failed[0].is_fallback is False
    assert success and success[0].is_fallback is True


async def test_stream_after_body_broken_does_not_fallback(db_session, monkeypatch):
    """正文已出后断流 → 不切备用，抛 AiProviderUnavailable（供 SSE error 帧）。"""
    monkeypatch.setattr(gateway_module, "FIRST_PACKET_TIMEOUT_SECONDS", 1.0)
    monkeypatch.setattr(gateway_module, "TOTAL_BUDGET_SECONDS", 0.4)
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="http://primary.example/v1", model_name="primary-broken",
    )
    await _insert_model(
        db_session, tenant_id, role="BACKUP", model_type="CHAT",
        base_url="http://backup.example/v1", model_name="backup-broken",
    )
    backup_calls: list[str] = []

    async def fake(self, config, messages, temperature, max_tokens):
        if config.priority_role == "PRIMARY":
            yield ("部分正文", None)
            await asyncio.sleep(5)  # 正文后卡死
            yield ("不应到达", None)
        else:
            backup_calls.append(config.model_name)
            yield ("备用不应使用", None)

    monkeypatch.setattr(LLMGateway, "_iter_stream_deltas", fake)
    gateway = LLMGateway(db_session, tenant_id)
    collected = []
    with pytest.raises(AiProviderUnavailableError):
        async for chunk in gateway.chat_completion_stream(messages=[{"role": "user", "content": "你好"}]):
            collected.append(chunk)

    assert collected and collected[0].delta == "部分正文"
    assert backup_calls == []

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 1
    assert logs[0].status == "FAILED" and logs[0].error_code == "STREAM_BROKEN"


async def test_stream_shared_total_budget_not_reset_on_failover(db_session, monkeypatch):
    """30s 总预算由主备共享；切备用不重置计时（此处按比例缩放验证）。"""
    monkeypatch.setattr(gateway_module, "FIRST_PACKET_TIMEOUT_SECONDS", 0.4)
    monkeypatch.setattr(gateway_module, "TOTAL_BUDGET_SECONDS", 0.5)
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="http://primary.example/v1", model_name="primary-budget",
    )
    await _insert_model(
        db_session, tenant_id, role="BACKUP", model_type="CHAT",
        base_url="http://backup.example/v1", model_name="backup-budget",
    )

    async def fake(self, config, messages, temperature, max_tokens):
        await asyncio.sleep(0.45)  # 超过首包 0.4s，两次尝试都超时
        yield ("late", None)

    monkeypatch.setattr(LLMGateway, "_iter_stream_deltas", fake)
    gateway = LLMGateway(db_session, tenant_id)
    start = time.perf_counter()
    with pytest.raises(AiProviderUnavailableError):
        async for _ in gateway.chat_completion_stream(messages=[{"role": "user", "content": "你好"}]):
            pass
    elapsed = time.perf_counter() - start

    # 若切换重置计时：两次各 ~0.4s ≈ 0.8s；共享预算应为 ~0.5s
    assert elapsed < 0.7, elapsed

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 2
    assert all(log.status == "FAILED" and log.error_code == "FIRST_PACKET_TIMEOUT" for log in logs)
    assert {log.is_fallback for log in logs} == {False, True}