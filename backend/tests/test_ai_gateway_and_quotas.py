"""AI 网关与配额测试（R11）：主备容灾与双流水、配额拦截与豁免、密钥脱敏、embeddings 分批。

S5-A 增补：SSRF 四路径连接前防护（回环/私网/链路本地/元数据/容器主机拒绝）与流式状态机修正
（首个非空正文 8s 首包、30s 共享总预算、已出正文后不再切备用）。
"""

import asyncio
import time
from urllib.parse import urlsplit

import httpx
import pytest
from sqlalchemy import func, select

from app.common.exceptions import (
    AiProviderUnavailableError,
    QuotaExceededError,
    RateLimitedError,
)
from app.core import net_guard
from app.core.database import SessionLocal
from app.core.net_guard import UnsafeUrlError, make_safe_target, validate_base_url_literal
from app.core.redis import get_redis
from app.core.security import encrypt_api_key, mask_api_key
from app.models import AiModelConfig, AiUsageLog, Tenant
from app.modules.ai_gateway import gateway as gateway_module
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.ai_gateway.service import AiModelConfigService
from app.modules.chat.agents.orchestrator import AgentOrchestrator, AgentPlan
from app.modules.chat.intent_router import IntentDecision
from app.modules.chat.models import Conversation
from app.modules.chat.skills import get_skill_for_agent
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

# ---------- M03-P1-01：受控出站传输绑定校验 IP（离线传输替身） ----------

_FAKE_IPS = {
    "api.example.com": "203.0.113.9",
    "primary.example": "203.0.113.10",
    "backup.example": "203.0.113.11",
}


def _install_offline_outbound(monkeypatch, handler):
    """将 resolve_safe_target 与 build_safe_client 替换为离线传输替身：无 DNS、无真实网络。"""
    captured: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return handler(request)

    transport = httpx.MockTransport(_handler)

    async def fake_resolve_safe_target(url: str):
        host = urlsplit(url).hostname or ""
        return make_safe_target(url, _FAKE_IPS.get(host, "203.0.113.9"))

    def fake_build_safe_client(*args, **kwargs):
        return httpx.AsyncClient(transport=transport, follow_redirects=False)

    monkeypatch.setattr(net_guard, "resolve_safe_target", fake_resolve_safe_target)
    monkeypatch.setattr(net_guard, "build_safe_client", fake_build_safe_client)
    return captured


def _sse(*frames: str) -> bytes:
    return "".join(f"data: {frame}\n\n" for frame in frames).encode("utf-8")


def _assert_bound(request: httpx.Request, *, host: str, ip: str) -> None:
    assert request.url.host == ip
    assert request.headers["host"] == host
    assert request.extensions.get("sni_hostname") == host


async def test_outbound_stream_binds_validated_ip(db_session, monkeypatch):
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://api.example.com/v1", model_name="bind-stream",
    )

    def handler(request):
        return httpx.Response(
            200,
            content=_sse(
                '{"choices":[{"delta":{"content":"hi"},"finish_reason":"stop"}]}',
                "[DONE]",
            ),
            headers={"content-type": "text/event-stream"},
        )

    captured = _install_offline_outbound(monkeypatch, handler)
    chunks = [
        chunk
        async for chunk in LLMGateway(db_session, tenant_id).chat_completion_stream(
            messages=[{"role": "user", "content": "x"}]
        )
    ]
    assert "".join(c.delta for c in chunks if c.delta) == "hi"
    _assert_bound(captured[0], host="api.example.com", ip="203.0.113.9")


async def test_outbound_chat_binds_validated_ip(db_session, monkeypatch):
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://api.example.com/v1", model_name="bind-chat",
    )

    def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    captured = _install_offline_outbound(monkeypatch, handler)
    result = await LLMGateway(db_session, tenant_id).chat_completion(
        messages=[{"role": "user", "content": "x"}]
    )
    assert result.content == "ok"
    _assert_bound(captured[0], host="api.example.com", ip="203.0.113.9")


async def test_outbound_embeddings_binds_validated_ip(db_session, monkeypatch):
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="EMBEDDING",
        base_url="https://api.example.com/v1", model_name="bind-embed",
    )

    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": [{"embedding": [0.1] * 8, "index": 0}],
                "usage": {"prompt_tokens": 1},
            },
        )

    captured = _install_offline_outbound(monkeypatch, handler)
    vectors = await LLMGateway(db_session, tenant_id).create_embeddings(["t"])
    assert len(vectors) == 1
    _assert_bound(captured[0], host="api.example.com", ip="203.0.113.9")


async def test_outbound_test_config_binds_validated_ip(db_session, monkeypatch):
    tenant_id = await _get_tenant_id(db_session)
    config = await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://api.example.com/v1", model_name="bind-test",
    )

    def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": "pong"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    captured = _install_offline_outbound(monkeypatch, handler)
    result = await AiModelConfigService(db_session).test_config(
        tenant_id=tenant_id, config_id=str(config.id)
    )
    assert result["success"] is True, result
    _assert_bound(captured[0], host="api.example.com", ip="203.0.113.9")


# ---------- M03-P1-02：首正文 8s 固定截止（虚拟时钟，usage-only 帧不重置） ----------


async def test_first_body_deadline_not_rearmed_by_usage_frames(db_session, monkeypatch):
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="http://primary.example/v1", model_name="usage-primary",
    )
    await _insert_model(
        db_session, tenant_id, role="BACKUP", model_type="CHAT",
        base_url="http://backup.example/v1", model_name="usage-backup",
    )

    class _VirtualClock:
        def __init__(self) -> None:
            self.t = 1000.0

        def monotonic(self) -> float:
            return self.t

        def perf_counter(self) -> float:
            return time.perf_counter()

    clock = _VirtualClock()
    monkeypatch.setattr(gateway_module, "time", clock)
    monkeypatch.setattr(gateway_module, "FIRST_PACKET_TIMEOUT_SECONDS", 8.0)
    monkeypatch.setattr(gateway_module, "TOTAL_BUDGET_SECONDS", 30.0)

    async def fake(self, config, messages, temperature, max_tokens):
        if config.priority_role == "PRIMARY":
            while True:
                clock.t += 3.0  # 累计 >8s 仍只有 usage、无正文
                yield ("", {"prompt_tokens": 1})
        else:
            clock.t += 0.1
            yield ("备用正文", None)
            yield ("", {"prompt_tokens": 2, "completion_tokens": 1})

    monkeypatch.setattr(LLMGateway, "_iter_stream_deltas", fake)
    gateway = LLMGateway(db_session, tenant_id)
    chunks = [
        c
        async for c in gateway.chat_completion_stream(
            messages=[{"role": "user", "content": "x"}]
        )
    ]
    assert "".join(c.delta for c in chunks if c.delta) == "备用正文"
    finished = [c for c in chunks if c.finished]
    assert finished and finished[0].result.is_fallback is True

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 2
    failed = [log for log in logs if log.status == "FAILED"]
    success = [log for log in logs if log.status == "SUCCESS"]
    assert failed and failed[0].error_code == "FIRST_PACKET_TIMEOUT"
    assert failed[0].is_fallback is False
    assert success and success[0].is_fallback is True


# ---------- M03-P1-03：区分显式完成标志与提前 EOF（离线传输替身） ----------


async def test_stream_complete_done_marker_succeeds(db_session, monkeypatch):
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://primary.example/v1", model_name="complete-primary",
    )

    def handler(request):
        return httpx.Response(
            200,
            content=_sse(
                '{"choices":[{"delta":{"content":"完整回答"},"finish_reason":"stop"}]}',
                "[DONE]",
            ),
            headers={"content-type": "text/event-stream"},
        )

    _install_offline_outbound(monkeypatch, handler)
    chunks = [
        c
        async for c in LLMGateway(db_session, tenant_id).chat_completion_stream(
            messages=[{"role": "user", "content": "x"}]
        )
    ]
    assert "".join(c.delta for c in chunks if c.delta) == "完整回答"
    finished = [c for c in chunks if c.finished]
    assert finished and finished[0].result.content == "完整回答"

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 1 and logs[0].status == "SUCCESS"


async def test_stream_premature_eof_after_body_broken_no_fallback(db_session, monkeypatch):
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://primary.example/v1", model_name="premature-primary",
    )
    await _insert_model(
        db_session, tenant_id, role="BACKUP", model_type="CHAT",
        base_url="https://backup.example/v1", model_name="premature-backup",
    )
    backup_calls: list[str] = []

    def handler(request):
        host = request.headers.get("host", "")
        if host.startswith("backup"):
            backup_calls.append(host)
            return httpx.Response(
                200,
                content=_sse(
                    '{"choices":[{"delta":{"content":"备用"},"finish_reason":"stop"}]}',
                    "[DONE]",
                ),
                headers={"content-type": "text/event-stream"},
            )
        # 部分正文后 EOF：无 [DONE]、无 finish_reason
        return httpx.Response(
            200,
            content=_sse('{"choices":[{"delta":{"content":"部分"}}]}'),
            headers={"content-type": "text/event-stream"},
        )

    _install_offline_outbound(monkeypatch, handler)
    collected = []
    with pytest.raises(AiProviderUnavailableError):
        async for chunk in LLMGateway(db_session, tenant_id).chat_completion_stream(
            messages=[{"role": "user", "content": "x"}]
        ):
            collected.append(chunk)
    assert "".join(c.delta for c in collected if c.delta) == "部分"
    assert backup_calls == []  # 已出正文后提前 EOF：不切备用

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 1
    assert logs[0].status == "FAILED" and logs[0].error_code == "STREAM_BROKEN"


async def test_stream_premature_eof_zero_body_triggers_fallback(db_session, monkeypatch):
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://primary.example/v1", model_name="zeroeof-primary",
    )
    await _insert_model(
        db_session, tenant_id, role="BACKUP", model_type="CHAT",
        base_url="https://backup.example/v1", model_name="zeroeof-backup",
    )

    def handler(request):
        host = request.headers.get("host", "")
        if host.startswith("backup"):
            return httpx.Response(
                200,
                content=_sse(
                    '{"choices":[{"delta":{"content":"备用完整"},"finish_reason":"stop"}]}',
                    "[DONE]",
                ),
                headers={"content-type": "text/event-stream"},
            )
        # 零正文 + 提前 EOF（首包阶段）
        return httpx.Response(200, content=b"", headers={"content-type": "text/event-stream"})

    _install_offline_outbound(monkeypatch, handler)
    chunks = [
        c
        async for c in LLMGateway(db_session, tenant_id).chat_completion_stream(
            messages=[{"role": "user", "content": "x"}]
        )
    ]
    assert "".join(c.delta for c in chunks if c.delta) == "备用完整"
    finished = [c for c in chunks if c.finished]
    assert finished and finished[0].result.is_fallback is True

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 2
    failed = [log for log in logs if log.status == "FAILED"]
    success = [log for log in logs if log.status == "SUCCESS"]
    assert failed and failed[0].error_code == "PREMATURE_EOF"
    assert failed[0].is_fallback is False
    assert success and success[0].is_fallback is True

# ---------- C-MASTER-MERGE@1：子调用不扣次 + Master 扣 1 次 ----------


async def test_multi_agent_subagent_usage_does_not_consume_quota(
    db_session, mock_llm, clean_env
):
    tenant = (
        await db_session.execute(select(Tenant).where(Tenant.code == "ynufe"))
    ).scalar_one()
    user = await insert_user(db_session, email="subquota@test.edu", role="STUDENT")
    await seed_quota_policy(db_session, role="STUDENT", daily=5)
    conversation = Conversation(tenant_id=tenant.id, user_id=user.id, title="quota")
    db_session.add(conversation)
    await db_session.commit()
    await db_session.refresh(conversation)

    gateway = LLMGateway(
        db_session,
        str(tenant.id),
        user_id=str(user.id),
        conversation_id=str(conversation.id),
    )
    orchestrator = AgentOrchestrator(
        session=db_session,
        tenant_id=str(tenant.id),
        user=user,
        conversation=conversation,
        gateway=gateway,
    )
    intent = IntentDecision("SERVICE_GUIDE", "学生证补办流程")
    plan = AgentPlan(
        agents=["academic", "service"],
        execution_mode="SEQUENTIAL",
        items=[
            ("academic", get_skill_for_agent("academic")),
            ("service", get_skill_for_agent("service")),
        ],
    )

    events = [
        event
        async for event in orchestrator.execute(
            plan,
            intent=intent,
            content="学生证补办流程",
            history=[],
            guide_context=None,
            tool_results=None,
        )
    ]
    assert any(event.event == "delta" for event in events)

    rows = (
        await db_session.execute(
            select(AiUsageLog.usage_type, func.count())
            .where(AiUsageLog.user_id == user.id)
            .group_by(AiUsageLog.usage_type)
        )
    ).all()
    assert {usage_type: count for usage_type, count in rows} == {
        "CHAT_SUBAGENT": 2,
        "CHAT": 1,
    }

    quota = QuotaService(db_session, get_redis(), str(tenant.id))
    summary = await quota.quota_summary(user=user)
    assert summary["used_today"] == 1
    assert summary["remaining_today"] == 4


async def test_admin_put_quota_policies_create_and_update_returns_200(client, db_session):
    """PUT /api/v1/admin/quota-policies 提交后 refresh 避免 updated_at MissingGreenlet 500。"""
    _, admin_h = await admin_headers(db_session)
    create_resp = await client.put(
        "/api/v1/admin/quota-policies",
        json={
            "policies": [
                {
                    "role": "STUDENT",
                    "daily_request_limit": 30,
                    "rate_limit_per_minute": 10,
                    "max_input_chars": 2000,
                }
            ]
        },
        headers=admin_h,
    )
    assert create_resp.status_code == 200, create_resp.text
    assert create_resp.json()["data"][0]["daily_request_limit"] == 30
    assert create_resp.json()["data"][0]["updated_at"]

    update_resp = await client.put(
        "/api/v1/admin/quota-policies",
        json={
            "policies": [
                {
                    "role": "STUDENT",
                    "daily_request_limit": 45,
                    "rate_limit_per_minute": 12,
                    "max_input_chars": 2500,
                }
            ]
        },
        headers=admin_h,
    )
    assert update_resp.status_code == 200, update_resp.text
    assert update_resp.json()["data"][0]["daily_request_limit"] == 45
    assert update_resp.json()["data"][0]["updated_at"]

# ---------- 第三阶段 S-M1/S-M3/S-M4/S-M5：网关与网络健壮性 ----------


async def test_ssrf_guard_rejects_cgnat_and_non_global():
    """S-M1：is_global 兜底，CGNAT 100.64.0.0/10（含 IPv4-mapped 形式）一律拒绝。"""
    for addr in ("100.64.0.1", "100.127.255.254"):
        with pytest.raises(UnsafeUrlError):
            validate_base_url_literal(f"http://{addr}/v1")
    with pytest.raises(UnsafeUrlError):
        validate_base_url_literal("http://[::ffff:100.64.0.1]/v1")
    # 公网字面量仍放行（不误伤合法目标）
    validate_base_url_literal("http://8.8.8.8/v1")


async def test_non_stream_response_over_limit_raises(db_session, monkeypatch):
    """S-M3：非流式响应体累计超 MAX_RESPONSE_BYTES 时抛错并写 FAILED 流水。"""
    monkeypatch.setattr(gateway_module, "MAX_RESPONSE_BYTES", 100)
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://api.example.com/v1", model_name="oversize-chat",
    )

    def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": "x" * 500}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    _install_offline_outbound(monkeypatch, handler)
    with pytest.raises(AiProviderUnavailableError):
        await LLMGateway(db_session, tenant_id).chat_completion(
            messages=[{"role": "user", "content": "x"}]
        )

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 1 and logs[0].status == "FAILED"


async def test_stream_line_over_limit_raises(db_session, monkeypatch):
    """S-M3：流式单行超 MAX_LINE_BYTES 时中断并写 FAILED 流水。"""
    monkeypatch.setattr(gateway_module, "MAX_LINE_BYTES", 100)
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://primary.example/v1", model_name="oversize-line",
    )

    def handler(request):
        big = ("data: " + "x" * 500 + "\n\n").encode("utf-8")
        return httpx.Response(200, content=big, headers={"content-type": "text/event-stream"})

    _install_offline_outbound(monkeypatch, handler)
    with pytest.raises(AiProviderUnavailableError):
        async for _ in LLMGateway(db_session, tenant_id).chat_completion_stream(
            messages=[{"role": "user", "content": "x"}]
        ):
            pass

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 1 and logs[0].status == "FAILED"


async def test_non_dict_usage_falls_back_without_bypassing_billing(db_session, monkeypatch):
    """S-M4：上游 usage 非 dict 时不抛 AttributeError，回退本地估算仍计费（不绕过）。"""
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://api.example.com/v1", model_name="bad-usage",
    )

    def handler(request):
        return httpx.Response(
            200,
            content=_sse(
                '{"choices":[{"delta":{"content":"回答"},"finish_reason":"stop"}],"usage":"oops"}',
                "[DONE]",
            ),
            headers={"content-type": "text/event-stream"},
        )

    _install_offline_outbound(monkeypatch, handler)
    chunks = [
        c
        async for c in LLMGateway(db_session, tenant_id).chat_completion_stream(
            messages=[{"role": "user", "content": "你好"}]
        )
    ]
    assert "".join(c.delta for c in chunks if c.delta) == "回答"
    finished = [c for c in chunks if c.finished]
    assert finished and finished[0].result.prompt_tokens > 0

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 1 and logs[0].status == "SUCCESS"
    assert logs[0].total_tokens > 0


async def test_client_abort_closes_stream_and_logs_client_aborted(db_session, monkeypatch):
    """S-M5：客户端断连（生成器被关闭）时关闭上游流并补写 FAILED(CLIENT_ABORTED)。"""
    tenant_id = await _get_tenant_id(db_session)
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://api.example.com/v1", model_name="abort-chat",
    )

    def handler(request):
        return httpx.Response(
            200,
            content=_sse(
                '{"choices":[{"delta":{"content":"第一帧"}}]}',
                '{"choices":[{"delta":{"content":"第二帧"}}]}',
                "[DONE]",
            ),
            headers={"content-type": "text/event-stream"},
        )

    _install_offline_outbound(monkeypatch, handler)
    gen = LLMGateway(db_session, tenant_id).chat_completion_stream(
        messages=[{"role": "user", "content": "x"}]
    )
    first = await gen.__anext__()
    assert first.delta == "第一帧"
    await gen.aclose()  # 模拟客户端断开

    await db_session.commit()
    logs = (await db_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 1
    assert logs[0].status == "FAILED" and logs[0].error_code == "CLIENT_ABORTED"

# ---------- P1-02：独立短事务落库 / 断连计费 / token 回退 ----------


async def test_client_aborted_log_survives_rollback_and_counts_quota(db_session, monkeypatch):
    """P1-02：断连流水走独立短事务，调用方回滚后仍存在，且按"实际输出"计入当日用量。"""
    tenant_id = await _get_tenant_id(db_session)
    user = await insert_user(db_session, email="abort-quota@test.edu", role="STUDENT")
    user_id = user.id
    await _insert_model(
        db_session, tenant_id, role="PRIMARY", model_type="CHAT",
        base_url="https://api.example.com/v1", model_name="abort-quota",
    )

    def handler(request):
        return httpx.Response(
            200,
            content=_sse(
                '{"choices":[{"delta":{"content":"已下发内容"}}]}',
                '{"choices":[{"delta":{"content":"未下发内容"}}]}',
                "[DONE]",
            ),
            headers={"content-type": "text/event-stream"},
        )

    _install_offline_outbound(monkeypatch, handler)
    gen = LLMGateway(
        db_session, tenant_id, user_id=str(user_id)
    ).chat_completion_stream(messages=[{"role": "user", "content": "请回答"}])
    assert (await gen.__anext__()).delta == "已下发内容"
    await gen.aclose()  # 客户端断开

    # 模拟 chat 服务断连路径上的 rollback：流水不得随之消失
    await db_session.rollback()

    async with SessionLocal() as fresh_session:
        logs = (await fresh_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 1
    assert logs[0].status == "FAILED" and logs[0].error_code == "CLIENT_ABORTED"
    assert logs[0].prompt_tokens > 0 and logs[0].completion_tokens > 0

    quota = QuotaService(db_session, get_redis(), tenant_id)
    assert await quota._used_today(user_id) == 1


async def test_upstream_5xx_log_is_independent_but_not_counted(db_session, monkeypatch):
    """P1-02：真正上游 5xx（未产出正文）独立落库，但保持免扣（不计入当日用量）。"""
    tenant_id = await _get_tenant_id(db_session)
    user = await insert_user(db_session, email="failfree@test.edu", role="STUDENT")
    user_id = user.id
    for role in ("PRIMARY", "BACKUP"):
        await _insert_model(
            db_session, tenant_id, role=role, model_type="CHAT",
            base_url=f"https://{role.lower()}.example/v1", model_name=f"failfree-{role}",
        )

    def handler(request):
        return httpx.Response(503, json={"error": "upstream down"})

    _install_offline_outbound(monkeypatch, handler)
    with pytest.raises(AiProviderUnavailableError):
        async for _ in LLMGateway(
            db_session, tenant_id, user_id=str(user_id)
        ).chat_completion_stream(messages=[{"role": "user", "content": "你好"}]):
            pass

    await db_session.rollback()
    async with SessionLocal() as fresh_session:
        logs = (await fresh_session.execute(select(AiUsageLog))).scalars().all()
    assert len(logs) == 2
    assert all(log.status == "FAILED" for log in logs)
    assert {log.error_code for log in logs} == {"SERVER_ERROR_5XX"}

    quota = QuotaService(db_session, get_redis(), tenant_id)
    assert await quota._used_today(user_id) == 0


async def test_tokens_from_zero_or_negative_usage_falls_back_to_tiktoken(db_session):
    """P1-02：上游返回 0/负 token 视为缺失，回退本地估算，不再以零 token 绕过计费。"""
    gateway = LLMGateway(db_session, "00000000-0000-0000-0000-000000000000")
    messages = [{"role": "user", "content": "你好世界"}]

    zero_prompt, zero_completion = gateway._tokens_from(
        {"prompt_tokens": 0, "completion_tokens": 0}, messages, "回答内容"
    )
    assert zero_prompt > 0 and zero_completion > 0

    neg_prompt, neg_completion = gateway._tokens_from(
        {"prompt_tokens": -5, "completion_tokens": -1}, messages, "回答内容"
    )
    assert neg_prompt > 0 and neg_completion > 0

    used_prompt, used_completion = gateway._tokens_from(
        {"prompt_tokens": 7, "completion_tokens": 3}, messages, "回答内容"
    )
    assert (used_prompt, used_completion) == (7, 3)