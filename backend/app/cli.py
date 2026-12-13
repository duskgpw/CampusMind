"""受控运维 CLI（design.md C-CLI@1）。

用法（在 backend/ 目录）：
    python -m app.cli init-system    # 幂等种子：默认租户/配额策略/知识分类/五类 Agent/可选初始管理员
    python -m app.cli create-admin   # 交互创建 ADMIN
    python -m app.cli seed-v11-demo [--tenant CODE] [--force]
                                     # 幂等写入 V1.1 演示数据（账号/模拟教务/6 Agent）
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
from app.models import AgentRegistry, KnowledgeCategory, QuotaPolicy, Tenant, User
from app.modules.campus_sim.seed_data import seed_v11_demo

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

AGENT_SEED: list[dict] = [
    {
        "agent_key": "master",
        "display_name": "Master Agent",
        "sort_order": 0,
        "supported_intents": [
            "CAMPUS_RAG",
            "GENERAL_CAMPUS",
            "ACADEMIC",
            "CAMPUS_LIFE",
            "SERVICE_GUIDE",
            "HYBRID",
            "GENERAL",
            "OUT_OF_SCOPE_PRIVATE",
        ],
        "tool_whitelist": [],
        "duty_prompt": (
            "你是云南财经大学智能校园助手的调度中枢（Master Agent）。"
            "你的职责是理解用户问题、判定意图、按需调度业务 Agent 并整合结果，不直接作答。"
            "判定意图时必须遵守：校园事实类问题走知识检索，教务与奖助政策走 Academic Agent，"
            "食堂宿舍网络等生活问题走 Campus Life Agent，办事流程走 Service Agent；"
            "同一问题涉及多个领域时按顺序或并行调度。若问题与校园无关或涉及隐私、违规内容，"
            "直接给出范围说明，不调用任何业务 Agent。无法判定时兜底为 GENERAL。"
        ),
    },
    {
        "agent_key": "campus_qa",
        "display_name": "Campus QA Agent",
        "sort_order": 1,
        "supported_intents": ["CAMPUS_RAG", "GENERAL_CAMPUS"],
        "tool_whitelist": ["kb_search", "doc_search", "datetime"],
        "duty_prompt": (
            "你是校园知识问答 Agent。你负责回答校园通用事实问题（校史校情、规章制度、校园设施等），"
            "必须基于知识库检索结果作答，并标注引用来源；知识库无依据时明确说明未查到，不得编造。"
            "需要当前日期、学期时间节点等信息时调用 datetime 工具。"
        ),
    },
    {
        "agent_key": "academic",
        "display_name": "Academic Agent",
        "sort_order": 2,
        "supported_intents": ["ACADEMIC"],
        "tool_whitelist": ["kb_search", "doc_search", "datetime", "calculate"],
        "duty_prompt": (
            "你是教务与学业事务 Agent。你负责解答选课、考试、成绩、学籍、休复学、毕业要求、"
            "奖学金与助学金政策等问题，优先检索教务管理、学生手册、奖助政策分类的知识库内容。"
            "涉及金额、学分、绩点等计算时调用 calculate 工具，并说明计算依据；"
            "无检索依据时必须如实说明，不得给出未经确认的政策口径。"
        ),
    },
    {
        "agent_key": "campus_life",
        "display_name": "Campus Life Agent",
        "sort_order": 3,
        "supported_intents": ["CAMPUS_LIFE"],
        "tool_whitelist": ["kb_search", "doc_search", "datetime"],
        "duty_prompt": (
            "你是校园生活服务 Agent。你负责解答食堂、宿舍、网络、校历、场馆开放、校园卡等生活服务问题，"
            "回答必须基于知识库检索结果并标注来源；涉及时间安排时调用 datetime 工具确认当前日期，"
            "避免给出过期的作息与开放信息。"
        ),
    },
    {
        "agent_key": "service",
        "display_name": "Service Agent",
        "sort_order": 4,
        "supported_intents": ["SERVICE_GUIDE"],
        "tool_whitelist": [
            "kb_search",
            "doc_search",
            "info_digest",
            # Wave2 P1-01：办事咨询可直查通知公告、常见问题与已发布指南业务表
            "notices",
            "faqs",
            "service_guides",
        ],
        "duty_prompt": (
            "你是办事指南 Agent。你负责解答各类办事流程问题（补办学生证、开具证明、报销、请假等），"
            "优先使用 service_guides 与指南类知识文档，按办理条件、所需材料、办理地点、办理时限的顺序组织回答。"
            "材料或步骤较多时调用 info_digest 汇总要点，并提示用户以学校官方渠道的正式通知为准。"
        ),
    },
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

        for seed in AGENT_SEED:
            exists = (
                await session.execute(
                    select(AgentRegistry).where(
                        AgentRegistry.tenant_id == tenant.id,
                        AgentRegistry.agent_key == seed["agent_key"],
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                session.add(
                    AgentRegistry(
                        tenant_id=tenant.id,
                        agent_key=seed["agent_key"],
                        display_name=seed["display_name"],
                        duty_prompt=seed["duty_prompt"],
                        supported_intents=seed["supported_intents"],
                        tool_whitelist=seed["tool_whitelist"],
                        model_type="CHAT",
                        enabled=True,
                        sort_order=seed["sort_order"],
                    )
                )
                print(f"[init-system] 已创建 Agent：{seed['display_name']}")
            else:
                print(f"[init-system] Agent 已存在，跳过：{seed['display_name']}")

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


async def seed_v11_demo_command(tenant_code: str, force: bool) -> int:
    """`seed-v11-demo`：幂等写入 V1.1 演示数据；`--force` 先清理演示行再重建。"""
    async with SessionLocal() as session:
        tenant = await _get_tenant(session, tenant_code)
        if tenant is None:
            print(f"租户不存在：{tenant_code}，请先执行 python -m app.cli init-system")
            return 1
        counts = await seed_v11_demo(session, tenant_id=tenant.id, force=force)
        summary = "，".join(f"{key}={value}" for key, value in counts.items())
        print(f"[seed-v11-demo] 租户 {tenant.code} force={force} 完成：{summary}")
    return 0


def _parse_seed_v11_demo_args(argv: list[str]) -> tuple[str, bool]:
    tenant_code = settings.DEFAULT_TENANT_CODE
    force = False
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--force":
            force = True
        elif arg.startswith("--tenant="):
            tenant_code = arg.split("=", 1)[1].strip()
        elif arg == "--tenant":
            index += 1
            if index >= len(argv):
                print("--tenant 缺少参数值")
                raise SystemExit(1)
            tenant_code = argv[index].strip()
        else:
            print(f"未知参数：{arg}")
            raise SystemExit(1)
        index += 1
    if not tenant_code:
        print("租户编码不能为空")
        raise SystemExit(1)
    return tenant_code, force


def main() -> None:
    commands = {
        "init-system": init_system,
        "create-admin": create_admin,
    }
    usage = "用法：python -m app.cli {init-system|create-admin|seed-v11-demo [--tenant CODE] [--force]}"
    if not sys.argv[1:]:
        print(usage)
        raise SystemExit(1)
    if sys.argv[1] == "seed-v11-demo":
        tenant_code, force = _parse_seed_v11_demo_args(sys.argv[2:])
        raise SystemExit(asyncio.run(seed_v11_demo_command(tenant_code, force)))
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        print(usage)
        raise SystemExit(1)
    raise SystemExit(asyncio.run(commands[sys.argv[1]]()))


if __name__ == "__main__":
    main()