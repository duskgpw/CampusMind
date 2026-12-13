"""CampusMind 后端应用骨架（T1）。

装配点唯一约定（design.md §2.1）：本文件由 T1 创建骨架（CORS、X-Request-ID 中间件、
全局异常处理、health 探针）；全部业务模块 router 的 include 由 T11 按
C-ROUTER-WIRING@1 独占完成，其余任务严禁修改本文件。
"""

import logging
import uuid

import redis.asyncio as aioredis
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.common.exceptions import AppError
from app.common.schemas import Envelope
from app.core.config import settings
from app.core.logging import request_id_var, setup_logging
from app.modules.ai_gateway.admin_router import admin_models_router
from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.chat.agents.admin_agents_router import admin_agents_router
from app.modules.chat.router import router as chat_router
from app.modules.guides.admin_router import admin_guides_router
from app.modules.guides.router import router as guides_router
from app.modules.knowledge.admin_router import admin_knowledge_router
from app.modules.notices.admin_router import admin_notices_router
from app.modules.notices.router import router as notices_router
from app.modules.personal.admin_router import admin_personal_router
from app.modules.personal.demo_router import demo_router
from app.modules.personal.knowledge_router import personal_knowledge_router
from app.modules.personal.notification_router import (
    router as personal_notification_router,
)
from app.modules.personal.profile_router import personal_profile_router
from app.modules.personal.student_router import student_router
from app.modules.personal.task_router import personal_task_router
from app.modules.personal.teacher_router import teacher_router
from app.modules.quotas.admin_router import admin_quota_router
from app.modules.quotas.router import quotas_router
from app.modules.quotas.usage_router import admin_usage_router
from app.modules.tenants.router import tenant_router
from app.modules.tickets.admin_router import admin_tickets_router
from app.modules.tickets.router import router as tickets_router
from app.modules.users.admin_router import admin_users_router
from app.modules.users.router import router as users_router

setup_logging(settings.ENV)
logger = logging.getLogger("app.main")

app = FastAPI(title=settings.APP_NAME)

# 开发环境前端源（vite 默认端口）；生产由反代同源托管，浏览器不触发 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """为每个请求生成/透传 X-Request-ID：写入 request.state.request_id 并回填响应头。"""
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = request_id
    token = request_id_var.set(request_id)
    try:
        response = await call_next(request)
    finally:
        request_id_var.reset(token)
    response.headers["X-Request-ID"] = request_id
    return response


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.http_status,
        content=Envelope(
            code=exc.code, message=exc.message, request_id=_request_id(request)
        ).model_dump(),
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # 仅回传字段级校验信息，不回显原始输入值
    errors = [
        {"loc": list(e.get("loc", [])), "msg": e.get("msg", ""), "type": e.get("type", "")}
        for e in exc.errors()
    ]
    return JSONResponse(
        status_code=400,
        content=Envelope(
            code="VALIDATION_ERROR",
            message="参数校验失败",
            data={"errors": errors},
            request_id=_request_id(request),
        ).model_dump(),
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = _request_id(request)
    logger.error(
        "未处理异常 path=%s method=%s request_id=%s",
        request.url.path,
        request.method,
        request_id,
        exc_info=exc,
    )
    # 响应体脱敏：不透出内部异常细节，仅以 request_id 关联日志排查
    return JSONResponse(
        status_code=500,
        content=Envelope(
            code="INTERNAL_ERROR",
            message="服务器内部错误，请稍后重试",
            request_id=request_id,
        ).model_dump(),
    )


# ---- health 探针（独立轻量探测，不依赖 T3/T4 的 database/redis 封装）----

_probe_engine: AsyncEngine | None = None
_probe_redis: aioredis.Redis | None = None


async def _check_db() -> bool:
    global _probe_engine
    try:
        if _probe_engine is None:
            _probe_engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
        async with _probe_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        logger.warning("health: PostgreSQL 连通检查失败", exc_info=True)
        return False


async def _check_redis() -> bool:
    global _probe_redis
    try:
        if _probe_redis is None:
            _probe_redis = aioredis.from_url(
                settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2
            )
        await _probe_redis.ping()
        return True
    except Exception:
        logger.warning("health: Redis 连通检查失败", exc_info=True)
        return False


@app.get("/api/v1/health")
async def health() -> JSONResponse:
    db_ok = await _check_db()
    redis_ok = await _check_redis()
    healthy = db_ok and redis_ok
    # P0-04：任一依赖不可用即 503，容器健康检查与反代据此摘除实例
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "healthy" if healthy else "degraded",
            "db": "up" if db_ok else "down",
            "redis": "up" if redis_ok else "down",
        },
    )


# ==== 模块 router 装配（T11 按 C-ROUTER-WIRING@1 顺序，tenant_router 首位）====
app.include_router(tenant_router)  # /api/v1/public（§2.3 澄清行：首位装配）
app.include_router(auth_router)  # /api/v1/auth
app.include_router(users_router)  # /api/v1/users
app.include_router(admin_users_router)  # /api/v1/admin/users
app.include_router(audit_router)  # /api/v1/admin/audit-logs
app.include_router(notices_router)  # /api/v1/notices
app.include_router(admin_notices_router)  # /api/v1/admin/notices
app.include_router(guides_router)  # /api/v1（含 /faqs 与 /guides）
app.include_router(admin_guides_router)  # /api/v1/admin（含 /admin/faqs 与 /admin/guides）
app.include_router(tickets_router)  # /api/v1/service-requests
app.include_router(admin_tickets_router)  # /api/v1/admin/service-requests
app.include_router(quotas_router)  # /api/v1/quotas
app.include_router(admin_quota_router)  # /api/v1/admin/quota-policies
app.include_router(admin_usage_router)  # /api/v1/admin/ai-usage
app.include_router(admin_models_router)  # /api/v1/admin/ai-models
app.include_router(admin_knowledge_router)  # /api/v1/admin/knowledge
app.include_router(chat_router)  # /api/v1/conversations
app.include_router(admin_agents_router)  # /api/v1/admin/agents & /agent-runs
# personal 域（V1.1）：各 router 自带 /api/v1 前缀，此处不重复加前缀
app.include_router(personal_profile_router)  # /api/v1/personal
app.include_router(personal_knowledge_router)  # /api/v1/personal/knowledge
app.include_router(personal_task_router)  # /api/v1/personal（tasks/schedules）
app.include_router(personal_notification_router)  # /api/v1/personal/notifications
# V1.1 P0-07（T6）：学生/教师/管理端/演示路由，均在末尾依次装配
app.include_router(student_router)  # /api/v1/student
app.include_router(teacher_router)  # /api/v1/teacher
app.include_router(admin_personal_router)  # /api/v1/admin（personal-profiles / personal-tasks）
# P0-03：生产默认不暴露演示重置路由（端点内另有 ENV/ENABLE_DEMO_RESET 守卫）
if settings.ENV != "prod":
    app.include_router(demo_router)  # /api/v1/admin/demo-env/reset
