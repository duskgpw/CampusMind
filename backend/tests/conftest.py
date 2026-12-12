"""测试基座（T18）。

环境策略：
- 数据库：独立测试 PG（TEST_DATABASE_URL，缺省 localhost/campusmind_test），经
  DATABASE_URL 环境变量注入，使应用全局 engine/SessionLocal 直接指向测试库；
  表结构用 Base.metadata.create_all（HNSW 与部分唯一索引属迁移专属 DDL，功能断言不依赖）；
  测试库不存在时自动经 postgres 系统库创建。
- Redis：独立逻辑库 db15（TEST_REDIS_URL），每用例 flushdb，与开发数据隔离。
- LLM 上游：默认 monkeypatch LLMGateway 三个契约方法（零网络、向量可控，
  全部基于 C-LLM-GATEWAY@1 冻结 dataclass，不猜测实现）；主备容灾与 embeddings
  分批用 uvicorn 线程 mock server 走真实 httpx 请求（主模型恒 503 模拟上游故障）。
- 事件循环：anyio pytest 插件驱动（httpx/starlette 传递依赖，无需 pytest-asyncio），
  每个 test 独立 loop；全局 engine 跨 loop 复用前每用例先 dispose 重建连接池。
"""

import asyncio
import base64
import hashlib
import json
import math
import os
import tempfile
import threading
import time
import uuid as uuid_module

import httpx
import pytest
import redis.asyncio as aioredis
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://campusmind:campusmind@localhost:5432/campusmind_test",
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")
LLM_MOCK_PORT = int(os.environ.get("LLM_MOCK_PORT", "8931"))

TEST_PASSWORD = "Passw0rd123"
TEST_TENANT_CODE = "ynufe"


def shanghai_today():
    """Asia/Shanghai 当日（配额统计口径）；Windows 缺 tzdata 时按 UTC+8 手动偏移。"""
    from datetime import UTC, datetime, timedelta

    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Asia/Shanghai")).date()
    except Exception:
        return (datetime.now(UTC) + timedelta(hours=8)).date()

# settings 在 import app.* 时 fail-fast 校验密钥，先注入测试密钥、测试库与测试上传目录
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-not-for-production")
os.environ.setdefault(
    "APP_MASTER_KEY",
    base64.b64encode(b"campusmind-test-master-key-32byt").decode(),
)
os.environ.setdefault(
    "UPLOAD_DIR", os.path.join(tempfile.gettempdir(), "campusmind-test-uploads")
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["REDIS_URL"] = TEST_REDIS_URL

from app.core import redis as redis_module  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AiUsageLog, QuotaPolicy, Tenant, User  # noqa: E402
from app.modules.knowledge import tasks as kb_tasks_module  # noqa: E402


# ---------- 事件循环后端（anyio pytest 插件） ----------


@pytest.fixture
def anyio_backend():
    return "asyncio"


# ---------- 数据库生命周期 ----------


def _ensure_test_database() -> None:
    """测试库不存在时经 postgres 系统库创建（CREATE DATABASE 不能在事务内执行）。"""
    url = make_url(TEST_DATABASE_URL)
    dbname = url.database

    async def _run() -> None:
        admin_engine = create_async_engine(
            url.set(database="postgres"), isolation_level="AUTOCOMMIT"
        )
        try:
            async with admin_engine.connect() as conn:
                exists = (
                    await conn.execute(
                        text("SELECT 1 FROM pg_database WHERE datname = :name"),
                        {"name": dbname},
                    )
                ).scalar()
                if not exists:
                    await conn.execute(text(f'CREATE DATABASE "{dbname}"'))
        finally:
            await admin_engine.dispose()

    asyncio.run(_run())


@pytest.fixture(scope="session", autouse=True)
def setup_database():
    _ensure_test_database()

    async def _rebuild_schema() -> None:
        """会话开始前整体重建 public schema（V1.1 新增列与旧库表结构不兼容）。

        `create_all` 只建缺失表、不会 ALTER 既有表；若沿用上次运行留下的旧结构，
        新列（如 `agent_run_logs.message_id`）会缺失。DROP SCHEMA CASCADE 会连带删除
        扩展对象，因此重建 schema 后需重新安装 pgcrypto / vector 扩展。
        """
        schema_engine = create_async_engine(TEST_DATABASE_URL)
        try:
            async with schema_engine.begin() as conn:
                await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
                await conn.execute(text("CREATE SCHEMA public"))
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
                await conn.run_sync(Base.metadata.create_all)
        finally:
            await schema_engine.dispose()

    asyncio.run(_rebuild_schema())
    yield


@pytest.fixture
async def clean_env():
    """每用例：清空全部业务表、重置 Redis、重建连接池，并种子默认租户。"""
    await engine.dispose()  # 丢弃上一个 event loop 的连接池，避免跨 loop 复用
    if redis_module._client is not None:
        try:
            await redis_module._client.aclose()
        except Exception:
            pass
        redis_module._client = None
    async with SessionLocal() as session:
        tables = ", ".join(f'"{t.name}"' for t in reversed(Base.metadata.sorted_tables))
        await session.execute(text(f"TRUNCATE {tables} CASCADE"))
        await session.commit()
        session.add(
            Tenant(
                code=TEST_TENANT_CODE,
                name="测试财经大学",
                ticket_disclaimer="测试免责声明：提交不代表学校正式受理。",
                suggested_questions=[],
            )
        )
        await session.commit()
    redis_client = aioredis.from_url(TEST_REDIS_URL)
    try:
        await redis_client.flushdb()
    finally:
        await redis_client.aclose()
    try:
        yield
    finally:
        if kb_tasks_module._arq_pool is not None:
            try:
                await kb_tasks_module._arq_pool.aclose()
            except Exception:
                pass
            kb_tasks_module._arq_pool = None
        if redis_module._client is not None:
            try:
                await redis_module._client.aclose()
            except Exception:
                pass
            redis_module._client = None
        await engine.dispose()


@pytest.fixture
async def db_session(clean_env):
    async with SessionLocal() as session:
        yield session


@pytest.fixture
async def client(clean_env):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
        yield http


# ---------- 认证与数据辅助 ----------


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _get_default_tenant_id(session) -> str:
    tenant = (
        await session.execute(select(Tenant).where(Tenant.code == TEST_TENANT_CODE))
    ).scalar_one()
    return str(tenant.id)


async def register_user(
    client, email: str, *, password: str = TEST_PASSWORD, display_name=None, extra=None
) -> dict:
    payload = {
        "email": email,
        "password": password,
        "display_name": display_name or email.split("@")[0],
    }
    if extra:
        payload.update(extra)
    resp = await client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["data"]


async def login_user(client, email: str, *, password: str = TEST_PASSWORD) -> dict:
    resp = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


async def login_headers(client, email: str, *, password: str = TEST_PASSWORD) -> dict:
    return bearer((await login_user(client, email, password=password))["access_token"])


async def insert_user(
    session,
    *,
    email: str,
    role: str,
    password: str = TEST_PASSWORD,
    status: str = "ACTIVE",
    display_name=None,
) -> User:
    tenant_id = await _get_default_tenant_id(session)
    user = User(
        tenant_id=tenant_id,
        email=email,
        display_name=display_name or email.split("@")[0],
        password_hash=hash_password(password),
        role=role,
        status=status,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def admin_headers(session) -> tuple[User, dict]:
    """直插 ADMIN 并签发 JWT（注册接口强制 STUDENT，无法经 HTTP 创建管理员）。"""
    user = await insert_user(
        session, email=f"admin-{uuid_module.uuid4().hex[:8]}@test.edu", role="ADMIN"
    )
    token = create_access_token(
        user_id=str(user.id), role="ADMIN", tenant_id=str(user.tenant_id)
    )
    return user, bearer(token)


async def seed_quota_policy(
    session, *, role: str = "STUDENT", daily: int = 30, rate: int = 6, max_chars: int = 2000
) -> QuotaPolicy:
    tenant_id = await _get_default_tenant_id(session)
    policy = QuotaPolicy(
        tenant_id=tenant_id,
        role=role,
        daily_request_limit=daily,
        rate_limit_per_minute=rate,
        max_input_chars=max_chars,
    )
    session.add(policy)
    await session.commit()
    await session.refresh(policy)
    return policy


async def upload_knowledge_document(
    client, headers: dict, *, filename: str, content: bytes, title: str = "测试文档", **form_extra
) -> dict:
    resp = await client.post(
        "/api/v1/admin/knowledge/documents",
        data={"title": title, "effective_status": "ACTIVE", **form_extra},
        files={"file": (filename, content, "application/octet-stream")},
        headers=headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["data"]


# ---------- Mock LLM 上游（契约方法级，零网络） ----------


@pytest.fixture
def mock_llm(monkeypatch):
    """替换 LLMGateway 的三个契约方法。

    向量规则：含"学生证"的文本 → 首维单位向量（相互检索必命中）；
    其余文本 → 文本哈希确定性向量（与单位向量相似度极低，必不命中）。
    生成行为：messages 中含拒答指令特征（"暂未检索到"/"无依据"）时输出拒答话术，
    否则输出正常回答——用于验证 T10 的无依据拒答注入链路。
    """
    from app.core.config import settings as app_settings
    from app.modules.ai_gateway.gateway import LLMGateway, LLMResult, StreamChunk

    calls: dict = {"chat_completion": [], "stream": [], "embeddings": []}

    def vector_for(text_value: str) -> list[float]:
        dim = app_settings.EMBEDDING_DIM
        if "学生证" in text_value:
            return [1.0] + [0.0] * (dim - 1)
        raw = hashlib.sha256(text_value.encode("utf-8")).digest()
        buf = (raw * (dim // len(raw) + 1))[:dim]
        vec = [b / 255.0 for b in buf]
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def last_user_text(messages) -> str:
        for message in reversed(messages or []):
            if message.get("role") == "user":
                return str(message.get("content", ""))
        return ""

    def refusal_requested(messages) -> bool:
        joined = json.dumps(messages, ensure_ascii=False)
        return "【无依据拒答指令】" in joined or "（本次未检索到相关资料）" in joined

    async def _record_mock_usage(gw, *, usage_type: str, prompt_tokens: int, completion_tokens: int):
        session = getattr(gw, "_session", None)
        tenant_id = getattr(gw, "_tenant_id", None)
        if session is None or not tenant_id:
            return
        user_id = getattr(gw, "_user_id", None)
        conversation_id = getattr(gw, "_conversation_id", None)
        session.add(
            AiUsageLog(
                tenant_id=uuid_module.UUID(str(tenant_id)),
                user_id=uuid_module.UUID(str(user_id)) if user_id else None,
                conversation_id=uuid_module.UUID(str(conversation_id)) if conversation_id else None,
                usage_date=shanghai_today(),
                usage_type=usage_type,
                provider="mock",
                model_name="mock-model",
                is_fallback=False,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                status="SUCCESS",
            )
        )
        await session.flush()

    async def fake_chat_completion(
        self,
        *,
        messages,
        temperature=None,
        max_tokens=None,
        model_type="CHAT",
        usage_type=None,
        **_kwargs,
    ):
        calls["chat_completion"].append(
            {"messages": messages, "model_type": model_type}
        )
        user_text = last_user_text(messages)
        if refusal_requested(messages):
            content = (
                "当前校园知识库中暂未检索到与该问题直接相关的官方文件依据，"
                "建议查阅学校官网最新通知或提交校园服务请求咨询相关部门。"
            )
        elif any(k in user_text for k in ("成绩", "一卡通余额", "学籍档案", "绩点")):
            content = json.dumps(
                {
                    "intent": "OUT_OF_SCOPE_PRIVATE",
                    "rewritten_query": user_text,
                    "intent_type": "OUT_OF_SCOPE_PRIVATE",
                    "search_query": user_text,
                },
                ensure_ascii=False,
            )
        else:
            query = user_text
            content = json.dumps(
                {
                    "intent": "CAMPUS_RAG",
                    "rewritten_query": query,
                    "intent_type": "CAMPUS_RAG",
                    "search_query": query,
                },
                ensure_ascii=False,
            )
        await _record_mock_usage(
            self,
            usage_type=usage_type or model_type,
            prompt_tokens=10,
            completion_tokens=8,
        )
        return LLMResult(
            content=content,
            model_name="mock-model",
            is_fallback=False,
            prompt_tokens=10,
            completion_tokens=8,
            latency_ms=3,
            config_id="mock-config",
            finish_reason="stop",
        )

    async def fake_chat_completion_stream(
        self,
        *,
        messages,
        temperature=None,
        max_tokens=None,
        model_type="CHAT",
        usage_type=None,
        **_kwargs,
    ):
        calls["stream"].append(
            {"messages": messages, "model_type": model_type}
        )
        if refusal_requested(messages):
            pieces = ["当前校园知识库中", "暂未检索到可靠依据。"]
        else:
            pieces = ["根据《学生证管理办法》，", "补办需持身份证到学生处办理。"]
        for piece in pieces:
            yield StreamChunk(delta=piece)
        await _record_mock_usage(
            self,
            usage_type=usage_type or model_type,
            prompt_tokens=20,
            completion_tokens=12,
        )
        yield StreamChunk(
            finished=True,
            result=LLMResult(
                content="".join(pieces),
                model_name="mock-model",
                is_fallback=False,
                prompt_tokens=20,
                completion_tokens=12,
                latency_ms=7,
                config_id="mock-config",
                finish_reason="stop",
            ),
        )

    async def fake_create_embeddings(self, texts):
        calls["embeddings"].append([str(t) for t in texts])
        return [vector_for(t) for t in texts]

    monkeypatch.setattr(LLMGateway, "chat_completion", fake_chat_completion)
    monkeypatch.setattr(LLMGateway, "chat_completion_stream", fake_chat_completion_stream)
    monkeypatch.setattr(LLMGateway, "create_embeddings", fake_create_embeddings)
    calls["vector_for"] = vector_for
    return calls


# ---------- 真实 HTTP mock 上游（主备容灾 / embeddings 分批） ----------


@pytest.fixture(scope="session")
def llm_http_mock():
    """/fail/* 恒 503（模拟主模型不可用）；/ok/* 返回标准 OpenAI 兼容响应。

    embed_calls 记录每次 /embeddings 请求的 input 数量，用于断言分批行为。
    """
    import uvicorn
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse

    embed_calls: list[int] = []
    state = {"fail_chat_calls": 0}
    mock_app = FastAPI()

    @mock_app.get("/health")
    async def health():
        return {"ok": True}

    @mock_app.api_route("/fail/{rest:path}", methods=["POST", "GET"])
    async def fail_all(rest: str):
        state["fail_chat_calls"] += 1
        return JSONResponse(
            status_code=503,
            content={"error": {"message": "primary upstream unavailable"}},
        )

    @mock_app.api_route("/ok/{rest:path}", methods=["POST", "GET"])
    async def ok_all(rest: str, request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        if "embeddings" in rest:
            inputs = body.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            dimensions = int(body.get("dimensions") or 1024)
            embed_calls.append(len(inputs))
            return {
                "data": [
                    {"embedding": [0.01] * dimensions, "index": i}
                    for i in range(len(inputs))
                ],
                "usage": {"prompt_tokens": len(inputs), "total_tokens": len(inputs)},
            }
        return {
            "choices": [
                {
                    "message": {"role": "assistant", "content": "备用模型模拟回答"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 9, "completion_tokens": 4, "total_tokens": 13},
            "model": "backup-mock-model",
        }

    config = uvicorn.Config(
        mock_app, host="127.0.0.1", port=LLM_MOCK_PORT, log_level="error"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.time() + 15
    ready = False
    while time.time() < deadline:
        try:
            with httpx.Client(timeout=0.5) as probe:
                if (
                    probe.get(f"http://127.0.0.1:{LLM_MOCK_PORT}/health").status_code
                    == 200
                ):
                    ready = True
                    break
        except Exception:
            time.sleep(0.2)
    if not ready:
        raise RuntimeError("LLM mock server 启动失败")

    yield {
        "base": f"http://127.0.0.1:{LLM_MOCK_PORT}",
        "embed_calls": embed_calls,
        "state": state,
    }

    server.should_exit = True
    thread.join(timeout=10)