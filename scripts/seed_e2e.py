#!/usr/bin/env python3
"""CampusMind E2E 种子脚本（在 api 容器内执行：CWD=/app，具备应用依赖与环境变量）。

幂等地创建/重置：
  - 演示账号（ADMIN，密码固定，便于聊天页登录且不受学生每日额度限制）
  - 三模式 Mock CHAT 模型配置（PRIMARY=mock-normal；mock-error/mock-fail 为 DISABLED 参考项）
  - 一个 EMBEDDING Mock 配置（避免检索类意图缺模型报错）
  - 一个演示会话

运行：docker exec campusmind-e2e-api python /scripts/seed_e2e.py
可用环境变量覆盖：MOCK_BASE_URL（默认 http://mockllm:8790/v1）、DEMO_EMAIL、DEMO_PASSWORD。
"""

from __future__ import annotations

import asyncio
import os
from decimal import Decimal

from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import encrypt_api_key, hash_password, mask_api_key
from app.models import AiModelConfig, Conversation, Tenant, User

DEMO_EMAIL = os.environ.get("DEMO_EMAIL", "demo@ynufe.edu.cn")
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "Demo123456")
DEMO_NAME = "演示用户"
MOCK_BASE_URL = os.environ.get("MOCK_BASE_URL", "http://mockllm:8790/v1")
MOCK_KEY = "sk-mock-demo"

# (name, model_type, model_name, priority_role)
MODEL_DEFS = [
    ("Mock-CHAT-Normal", "CHAT", "mock-normal", "PRIMARY"),
    ("Mock-CHAT-Error", "CHAT", "mock-error", "DISABLED"),
    ("Mock-CHAT-Fail", "CHAT", "mock-fail", "DISABLED"),
    ("Mock-Embedding", "EMBEDDING", "mock-embed", "PRIMARY"),
]


async def main() -> int:
    async with SessionLocal() as session:
        tenant = (
            await session.execute(select(Tenant).where(Tenant.code == settings.DEFAULT_TENANT_CODE))
        ).scalar_one_or_none()
        if tenant is None:
            print("[seed] 默认租户不存在，请先执行 python -m app.cli init-system")
            return 1

        user = (
            await session.execute(
                select(User).where(User.tenant_id == tenant.id, User.email == DEMO_EMAIL)
            )
        ).scalar_one_or_none()
        if user is None:
            user = User(
                tenant_id=tenant.id,
                email=DEMO_EMAIL,
                display_name=DEMO_NAME,
                password_hash=hash_password(DEMO_PASSWORD),
                role="ADMIN",
                status="ACTIVE",
            )
            session.add(user)
            await session.flush()
            print(f"[seed] 已创建演示账号 {DEMO_EMAIL}")
        else:
            user.password_hash = hash_password(DEMO_PASSWORD)
            user.role = "ADMIN"
            user.status = "ACTIVE"
            print(f"[seed] 演示账号已存在，已重置密码/角色 {DEMO_EMAIL}")

        for name, model_type, model_name, role in MODEL_DEFS:
            exists = (
                await session.execute(
                    select(AiModelConfig).where(
                        AiModelConfig.tenant_id == tenant.id, AiModelConfig.name == name
                    )
                )
            ).scalar_one_or_none()
            if exists is not None:
                exists.model_type = model_type
                exists.base_url = MOCK_BASE_URL
                exists.model_name = model_name
                exists.priority_role = role
                exists.encrypted_api_key = encrypt_api_key(MOCK_KEY)
                exists.api_key_preview = mask_api_key(MOCK_KEY)
                print(f"[seed] 更新模型配置 {name} ({role})")
                continue
            session.add(
                AiModelConfig(
                    tenant_id=tenant.id,
                    name=name,
                    model_type=model_type,
                    provider="openai_compatible",
                    base_url=MOCK_BASE_URL,
                    model_name=model_name,
                    encrypted_api_key=encrypt_api_key(MOCK_KEY),
                    api_key_preview=mask_api_key(MOCK_KEY),
                    priority_role=role,
                    temperature=Decimal("0.30"),
                    max_tokens=512,
                    timeout_seconds=30,
                    input_price_per_1k=Decimal("0"),
                    output_price_per_1k=Decimal("0"),
                    updated_by=user.id,
                )
            )
            print(f"[seed] 创建模型配置 {name} ({role})")

        conv = (
            await session.execute(
                select(Conversation).where(Conversation.user_id == user.id).limit(1)
            )
        ).scalars().first()
        if conv is None:
            session.add(
                Conversation(
                    tenant_id=tenant.id, user_id=user.id, title="三态证据演示会话"
                )
            )
            print("[seed] 已创建演示会话")

        await session.commit()
        print(
            "[seed] 完成 | tenant=%s | demo=%s / %s | mock_base=%s"
            % (tenant.code, DEMO_EMAIL, DEMO_PASSWORD, MOCK_BASE_URL)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))