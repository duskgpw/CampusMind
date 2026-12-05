#!/usr/bin/env python3
"""幂等补齐阶段 7 所需知识分类与办事指南（本地联调预置）。

在 campusmind-api 容器内执行（CWD=/app）：

    docker run --rm --network campusmind_default --env-file .env \
        -v "D:/CampusMind/scripts:/scripts" \
        -e PYTHONPATH=/app \
        -e DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@postgres:5432/campusmind \
        campusmind-api:latest python /scripts/seed_categories_guides.py

- 知识分类：在 cli.py 已有 4 类（教务管理/学生手册/奖助政策/生活服务）基础上
  补齐 school_overview（学校概况）/colleges（学院院系）/service_guides（办事指南），
  合计 7 类；已存在则跳过，不覆盖管理员后续改名。
- 办事指南：service_guides 表幂等预置 4 条常见公开办事流程（按标题判重），
  created_by 指向预置管理员（默认 admin@ynufe.edu.cn，可由 ADMIN_EMAIL 覆盖）。
"""

from __future__ import annotations

import asyncio
import os
import sys

from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import KnowledgeCategory, ServiceGuide, Tenant, User

ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@ynufe.edu.cn").strip().lower()

EXTRA_CATEGORIES: list[tuple[str, str, str]] = [
    ("school_overview", "学校概况", "学校简介、历史沿革、办学定位、组织机构"),
    ("colleges", "学院院系", "学院/系/专业设置与各学院简介"),
    ("service_guides", "办事指南", "入学、证明开具、缴费、补办等办事流程"),
]

DISCLAIMER = "本流程为公开信息整理，最终以云南财经大学官方最新通知为准。"

SERVICE_GUIDES: list[dict] = [
    {
        "title": "学生证补办",
        "category": "教务办事",
        "department": "教务处",
        "target_roles": "在校学生",
        "summary": "学生证遗失或损坏后的补办流程与所需材料。",
        "process_content": (
            "一、办理条件：学生证遗失、损毁或信息变更的在校学生。\n"
            "二、所需材料：本人有效身份证件、一寸免冠照片、学生证遗失说明（部分学院要求辅导员签字）。\n"
            "三、办理流程：向所在学院提交补办申请 → 学院审核 → 教务处学籍管理科室受理并制证 → 领取新证。\n"
            "四、办理地点：教务处学籍管理窗口（以学校最新公布的办公地点为准）。\n"
            "五、办理时限：一般 3~5 个工作日，寒暑假及节假日顺延。\n"
            "六、注意事项：补办期间如需证明在校身份，可申请开具在读证明。\n"
            + DISCLAIMER
        ),
        "external_link": "https://www.ynufe.edu.cn/",
        "sort_order": 1,
    },
    {
        "title": "在读与学籍证明开具",
        "category": "教务办事",
        "department": "教务处",
        "target_roles": "在校学生",
        "summary": "开具在读证明、学籍证明的办理条件、材料与流程。",
        "process_content": (
            "一、适用范围：升学、就业、实习、签证等需要证明在读或学籍状态的在校学生。\n"
            "二、所需材料：本人有效身份证件或学生证；委托他人办理需提供委托书及代办人证件。\n"
            "三、办理流程：登录学校办事大厅或前往所在学院提出申请 → 学院/教务处核验学籍信息 → 出具证明并加盖公章。\n"
            "四、办理地点：教务处学籍管理窗口或学校一站式服务大厅。\n"
            "五、办理时限：现场办理一般当日办结；线上申请按平台提示时限。\n"
            "六、注意事项：证明内容与用途请提前说明，部分用途需使用学校统一模板。\n"
            + DISCLAIMER
        ),
        "external_link": "https://www.ynufe.edu.cn/",
        "sort_order": 2,
    },
    {
        "title": "校园一卡通挂失补办",
        "category": "生活服务",
        "department": "后勤服务集团 / 校园卡管理中心",
        "target_roles": "全体师生",
        "summary": "校园一卡通（校园卡）遗失后的挂失、解挂与补办流程。",
        "process_content": (
            "一、挂失：发现卡片遗失后，立即通过校园卡自助终端、校园卡服务网站或服务窗口挂失，避免余额损失。\n"
            "二、解挂：找回原卡后可凭有效身份证件到校园卡服务窗口办理解挂。\n"
            "三、补办材料：本人有效身份证件或学生证；补办需缴纳工本费（以学校公布标准为准）。\n"
            "四、办理流程：挂失 → 到校园卡服务中心提交补办申请 → 缴纳工本费 → 领取新卡并激活。\n"
            "五、办理地点：校园卡服务中心（各校区服务点以学校最新公布为准）。\n"
            "六、注意事项：新卡启用后原卡作废；补办期间可使用临时卡或线上支付方式就餐。\n"
            + DISCLAIMER
        ),
        "external_link": "https://www.ynufe.edu.cn/",
        "sort_order": 3,
    },
    {
        "title": "学费住宿费缴纳指引",
        "category": "财务缴费",
        "department": "财务处",
        "target_roles": "在校学生",
        "summary": "学费、住宿费缴纳渠道、时间节点与票据获取说明。",
        "process_content": (
            "一、缴费时间：按学校每学年发布的缴费通知执行，通常在开学注册前完成。\n"
            "二、缴费渠道：学校官方缴费平台、指定银行代收或学校公布的其他线上渠道；请勿向非官方账户转账。\n"
            "三、缴费标准：学费按专业收费标准执行，住宿费按宿舍类型标准执行，具体以学校公示为准。\n"
            "四、票据获取：缴费成功后可在官方缴费平台下载电子票据，或按通知到财务处办理。\n"
            "五、缓缴与助学：家庭经济困难学生可按学校规定申请绿色通道、助学贷款或缓缴。\n"
            "六、注意事项：缴费前核对姓名、学号与金额；如遇异常扣款请及时联系财务处。\n"
            + DISCLAIMER
        ),
        "external_link": "https://www.ynufe.edu.cn/",
        "sort_order": 4,
    },
]


async def main() -> int:
    async with SessionLocal() as session:
        tenant = (
            await session.execute(select(Tenant).where(Tenant.code == settings.DEFAULT_TENANT_CODE))
        ).scalar_one_or_none()
        if tenant is None:
            print("[seed-guides] 默认租户不存在，请先执行 python -m app.cli init-system")
            return 1

        existing_codes = set(
            (
                await session.execute(
                    select(KnowledgeCategory.code).where(
                        KnowledgeCategory.tenant_id == tenant.id
                    )
                )
            ).scalars()
        )
        for i, (code, name, description) in enumerate(EXTRA_CATEGORIES, start=5):
            if code in existing_codes:
                print(f"[seed-guides] 知识分类已存在，跳过：{name}（{code}）")
                continue
            session.add(
                KnowledgeCategory(
                    tenant_id=tenant.id,
                    code=code,
                    name=name,
                    sort_order=i,
                    description=description,
                )
            )
            print(f"[seed-guides] 已创建知识分类：{name}（{code}）")

        admin = (
            await session.execute(
                select(User).where(User.tenant_id == tenant.id, User.email == ADMIN_EMAIL)
            )
        ).scalar_one_or_none()
        if admin is None:
            print(f"[seed-guides] 管理员 {ADMIN_EMAIL} 不存在，请先执行 scripts/seed_admin.py")
            return 1

        for guide in SERVICE_GUIDES:
            exists = (
                await session.execute(
                    select(ServiceGuide).where(
                        ServiceGuide.tenant_id == tenant.id,
                        ServiceGuide.title == guide["title"],
                    )
                )
            ).scalar_one_or_none()
            if exists is not None:
                print(f"[seed-guides] 办事指南已存在，跳过：{guide['title']}")
                continue
            session.add(
                ServiceGuide(
                    tenant_id=tenant.id,
                    title=guide["title"],
                    category=guide["category"],
                    department=guide["department"],
                    target_roles=guide["target_roles"],
                    summary=guide["summary"],
                    process_content=guide["process_content"],
                    external_link=guide["external_link"],
                    sort_order=guide["sort_order"],
                    status="PUBLISHED",
                    created_by=admin.id,
                )
            )
            print(f"[seed-guides] 已创建办事指南：{guide['title']}")

        await session.commit()

    print("[seed-guides] 完成")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))