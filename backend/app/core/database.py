"""异步数据库底座（design.md C-DB-MODELS@1）：AsyncEngine + sessionmaker + Base。

import 本模块不建立任何数据库连接（连接惰性建立）；
Base 与全部模型注册见 app/models/__init__.py。
"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

# 连接池承载 25 路并发 SSE（流式期间请求长持有连接）：pool_size+max_overflow=40，避免池耗尽阻塞。
engine = create_async_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=20,
    max_overflow=20,
    pool_timeout=30,
)
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    """全部 ORM 模型的公共声明基类。"""


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：请求级 session，请求结束自动归还连接。"""
    async with SessionLocal() as session:
        yield session