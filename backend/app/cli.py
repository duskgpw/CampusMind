"""受控运维 CLI（design.md C-CLI@1）。

用法（在 backend/ 目录）：
    python -m app.cli init-system    # 幂等种子：默认租户/配额策略/知识分类/可选初始管理员
    python -m app.cli create-admin   # 交互创建 ADMIN
"""

import asyncio
import getpass
import sys

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password  # C-SECURITY@1 冻结契约签名
from app.models import KnowledgeCategory, QuotaPolicy, Tenant, User

WELCOME_MESSAGE_SEED = (
    "你好，我是云南财经大学智能校园助手。你可以查询校规校纪与办事指南，"
    "也可以直接向我提问校园相关的任何问题。"
)
TICKET_DISCLAIMER_SEED = (
    "本服务请求仅作为师生与相关部门的线上沟通渠道，提交后由相关老师人工跟进处理，"
    "不代表学校正式受理结果。重要事项请以教务处、学生处等学校官方渠道发布的正式通知为准。"
)
SUGGESTED_QUESTIONS_SEED = [
    "本科生补办学生证需要哪些材料？",
    "国家奖学金的申请条件是什么？",
    "如何办理休学与复学手续？",
    "校园卡丢失了怎么补办？",
]
QUOTA_SEED: list[tuple[str, int]] = [("STUDENT", 30), ("TEACHER", 100)]
CATEGORY_SEED: list[tuple[str, str]] = [
    ("academic_affairs", "教务管理"),
    ("student_handbook", "学生手册"),
    ("aid_policy", "奖助政策"),
    ("life_service", "生活服务"),
]


async def _get_tenant(session: AsyncSession, code: str) -> Tenant | None:
    return (
        await session.execute(select(Tenant).where(Tenant.code == code))
    ).scalar_one_or_none()


async def _get_user(session: AsyncSession, tenant_id: str, email: str) -> User | None:
    return (
        await session.execute(
            select(User).where(User.tenant_id == tenant_id, User.email == email)
        )
    ).scalar_one_or_none()


async def init_system() -> int:
    """幂等种子：已存在的记录跳过；唯一键冲突兜底回滚，退出码 0。"""
    async with SessionLocal() as session:
        tenant = await _get_tenant(session, settings.DEFAULT_TENANT_CODE)
        if tenant is None:
            tenant = Tenant(
                code=settings.DEFAULT_TENANT_CODE,
                name="云南财经大学",
                short_name="云财",
                welcome_title="欢迎使用智能校园助手",
                welcome_message=WELCOME_MESSAGE_SEED,
                ticket_disclaimer=TICKET_DISCLAIMER_SEED,
                suggested_questions=SUGGESTED_QUESTIONS_SEED,
            )
            session.add(tenant)
            await session.flush()
            print(f"[init-system] 已创建默认租户 {tenant.code}（{tenant.name}）")
        else:
            print(f"[init-system] 默认租户已存在，跳过（{tenant.code}）")

        for role, daily_limit in QUOTA_SEED:
            exists = (
                await session.execute(
                    select(QuotaPolicy).where(
                        QuotaPolicy.tenant_id == tenant.id, QuotaPolicy.role == role
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                session.add(
                    QuotaPolicy(
                        tenant_id=tenant.id,
                        role=role,
                        daily_request_limit=daily_limit,
                        rate_limit_per_minute=6,
                        max_input_chars=2000,
                    )
                )
                print(f"[init-system] 已创建 {role} 配额策略（{daily_limit} 次/日）")
            else:
                print(f"[init-system] {role} 配额策略已存在，跳过")

        for i, (code, name) in enumerate(CATEGORY_SEED):
            exists = (
                await session.execute(
                    select(KnowledgeCategory).where(
                        KnowledgeCategory.tenant_id == tenant.id,
                        KnowledgeCategory.code == code,
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                session.add(
                    KnowledgeCategory(
                        tenant_id=tenant.id, code=code, name=name, sort_order=i + 1
                    )
                )
                print(f"[init-system] 已创建知识分类：{name}")
            else:
                print(f"[init-system] 知识分类已存在，跳过：{name}")

        if settings.INITIAL_ADMIN_EMAIL and settings.INITIAL_ADMIN_PASSWORD:
            email = settings.INITIAL_ADMIN_EMAIL.strip().lower()
            if await _get_user(session, tenant.id, email) is None:
                session.add(
                    User(
                        tenant_id=tenant.id,
                        email=email,
                        display_name=email.split("@")[0],
                        password_hash=hash_password(settings.INITIAL_ADMIN_PASSWORD),
                        role="ADMIN",
                        status="ACTIVE",
                    )
                )
                print(f"[init-system] 已创建初始管理员 {email}")
            else:
                print(f"[init-system] 初始管理员已存在，跳过（{email}）")
        else:
            print("[init-system] 未配置 INITIAL_ADMIN_EMAIL/INITIAL_ADMIN_PASSWORD，跳过管理员创建")

        try:
            await session.commit()
        except IntegrityError:
            # 并发重复执行兜底：按契约"唯一键冲突跳过不报错，退出码 0"
            await session.rollback()
            print("[init-system] 检测到唯一键冲突，已按幂等约定跳过")

    print("[init-system] 完成")
    return 0


def _validate_admin_password(password: str) -> str | None:
    if len(password) < 8 or not any(c.isalpha() for c in password) or not any(
        c.isdigit() for c in password
    ):
        return "密码需至少 8 位且同时包含字母与数字"
    return None


async def create_admin() -> int:
    email = input("管理员邮箱: ").strip().lower()
    if "@" not in email:
        print("邮箱格式不合法")
        return 1
    password = getpass.getpass("密码: ")
    confirm = getpass.getpass("确认密码: ")
    if password != confirm:
        print("两次输入的密码不一致")
        return 1
    error = _validate_admin_password(password)
    if error:
        print(error)
        return 1

    async with SessionLocal() as session:
        tenant = await _get_tenant(session, settings.DEFAULT_TENANT_CODE)
        if tenant is None:
            print("默认租户不存在，请先执行 python -m app.cli init-system")
            return 1
        if await _get_user(session, tenant.id, email) is not None:
            print(f"邮箱已被占用：{email}")
            return 1
        session.add(
            User(
                tenant_id=tenant.id,
                email=email,
                display_name=email.split("@")[0],
                password_hash=hash_password(password),
                role="ADMIN",
                status="ACTIVE",
            )
        )
        await session.commit()
        print(f"已创建管理员 {email}")
    return 0


def main() -> None:
    commands = {
        "init-system": init_system,
        "create-admin": create_admin,
    }
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        print("用法：python -m app.cli {init-system|create-admin}")
        raise SystemExit(1)
    raise SystemExit(asyncio.run(commands[sys.argv[1]]()))


if __name__ == "__main__":
    main()