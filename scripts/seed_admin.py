#!/usr/bin/env python3
"""幂等预置本地联调管理员账号（阶段 7 Step 2）。

在 campusmind-api 容器内执行（CWD=/app，可导入 app 包）：

    docker run --rm --network campusmind_default --env-file .env \
        -v "D:/CampusMind/scripts:/scripts" \
        -e PYTHONPATH=/app \
        -e DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@postgres:5432/campusmind \
        campusmind-api:latest python /scripts/seed_admin.py

默认账号：admin@ynufe.edu.cn / Admin123456（本地演示用，可用环境变量覆盖
ADMIN_EMAIL / ADMIN_PASSWORD / ADMIN_DISPLAY_NAME）。密码只用于本地联调，
禁止写入版本库或生产环境。
"""

from __future__ import annotations

import asyncio
import os
import sys

from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import Tenant, User

ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@ynufe.edu.cn").strip().lower()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin123456")
ADMIN_DISPLAY_NAME = os.environ.get("ADMIN_DISPLAY_NAME", "系统管理员")


async def main() -> int:
    if len(ADMIN_PASSWORD) < 8 or not any(c.isalpha() for c in ADMIN_PASSWORD) or not any(
        c.isdigit() for c in ADMIN_PASSWORD
    ):
        print("[seed-admin] 密码需至少 8 位且同时包含字母与数字")
        return 1

    async with SessionLocal() as session:
        tenant = (
            await session.execute(select(Tenant).where(Tenant.code == settings.DEFAULT_TENANT_CODE))
        ).scalar_one_or_none()
        if tenant is None:
            print("[seed-admin] 默认租户不存在，请先执行 python -m app.cli init-system")
            return 1

        user = (
            await session.execute(
                select(User).where(User.tenant_id == tenant.id, User.email == ADMIN_EMAIL)
            )
        ).scalar_one_or_none()

        if user is None:
            session.add(
                User(
                    tenant_id=tenant.id,
                    email=ADMIN_EMAIL,
                    display_name=ADMIN_DISPLAY_NAME,
                    password_hash=hash_password(ADMIN_PASSWORD),
                    role="ADMIN",
                    status="ACTIVE",
                )
            )
            print(f"[seed-admin] 已创建管理员 {ADMIN_EMAIL}")
        else:
            # 幂等：确保既有账号具备本地联调所需的管理员权限与可登录密码
            user.role = "ADMIN"
            user.status = "ACTIVE"
            user.password_hash = hash_password(ADMIN_PASSWORD)
            print(f"[seed-admin] 管理员已存在，已重置密码并确认 ADMIN/ACTIVE（{ADMIN_EMAIL}）")

        await session.commit()

    print("[seed-admin] 租户=%s 账号=%s" % (settings.DEFAULT_TENANT_CODE, ADMIN_EMAIL))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))