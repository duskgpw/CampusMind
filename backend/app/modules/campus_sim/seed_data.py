"""V1.1 演示数据集种子（design.md C-SEED@1）。

`seed_v11_demo` 在单个事务内按自然键 upsert 8 个演示账号、模拟教务/业务实体、
`personal_profiles`、演示日程与 6 条 `agent_registry` 行。`force=True` 先按
C-SEED@1 删除顺序清理本租户**演示行**（`is_mock_data=true` 的 sim_*/business_*、
演示账号名下的 personal_*），再重建；真实用户与真实数据不受影响。

演示账号的识别口径：固定邮箱集合 `student1..5@ynufe.edu.cn` /
`teacher1..3@ynufe.edu.cn`。已存在的同名账号一律复用（不改密码、不删除）；
仅当该账号没有个人档案或档案为 `is_mock_data=true` 时才视为演示账号，
参与 force 清理与 personal_* 重建。删除用户前再检查是否存在对话、文档、工单、
审计等外部引用（见 `_REFERENCE_CHECKS`），有引用者保留。
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time
from decimal import Decimal

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.models import (
    AgentRegistry,
    AuditLog,
    BusinessApplication,
    BusinessAssignment,
    BusinessAssignmentSubmission,
    BusinessNotification,
    BusinessNotificationRecipient,
    BusinessRepairOrder,
    Conversation,
    Faq,
    KnowledgeDocument,
    Notice,
    PersonalProfile,
    PersonalSchedule,
    PersonalTask,
    RoleApplication,
    ServiceGuide,
    ServiceRequest,
    SimClass,
    SimCourse,
    SimCourseEnrollment,
    SimExam,
    SimGrade,
    User,
)
from app.modules.chat.agents.seed_agents import agent_seed_rows

SEMESTER = "2026-2027-1"
DEMO_PASSWORD_FALLBACK = "Demo@12345"
DEMO_STUDENT_EMAILS = tuple(f"student{i}@ynufe.edu.cn" for i in range(1, 6))
DEMO_TEACHER_EMAILS = tuple(f"teacher{i}@ynufe.edu.cn" for i in range(1, 4))
DEMO_EMAILS = DEMO_STUDENT_EMAILS + DEMO_TEACHER_EMAILS
DEMO_EMAIL_SET = frozenset(DEMO_EMAILS)

_CLASSES: tuple[dict, ...] = (
    {
        "class_code": "SIM-2024-CS-01",
        "class_name": "计算机科学与技术2024级1班",
        "college": "信息学院",
        "major": "计算机科学与技术",
        "grade": "2024",
        "head_teacher_no": "SIM-T001",
        "student_count": 3,
    },
    {
        "class_code": "SIM-2024-AI-01",
        "class_name": "人工智能2024级1班",
        "college": "信息学院",
        "major": "人工智能",
        "grade": "2024",
        "head_teacher_no": "SIM-T002",
        "student_count": 2,
    },
)

_STUDENTS: tuple[dict, ...] = (
    {
        "email": "student1@ynufe.edu.cn",
        "staff_no": "SIM-S001",
        "full_name": "陈嘉禾",
        "class_code": "SIM-2024-CS-01",
        "dorm_building": "荟华苑",
        "dorm_room": "101",
        "phone_mock": "13800000001",
    },
    {
        "email": "student2@ynufe.edu.cn",
        "staff_no": "SIM-S002",
        "full_name": "李雨桐",
        "class_code": "SIM-2024-CS-01",
        "dorm_building": "荟华苑",
        "dorm_room": "102",
        "phone_mock": "13800000002",
    },
    {
        "email": "student3@ynufe.edu.cn",
        "staff_no": "SIM-S003",
        "full_name": "王思远",
        "class_code": "SIM-2024-CS-01",
        "dorm_building": "荟华苑",
        "dorm_room": "103",
        "phone_mock": "13800000003",
    },
    {
        "email": "student4@ynufe.edu.cn",
        "staff_no": "SIM-S004",
        "full_name": "赵一帆",
        "class_code": "SIM-2024-AI-01",
        "dorm_building": "英华苑",
        "dorm_room": "201",
        "phone_mock": "13800000004",
    },
    {
        "email": "student5@ynufe.edu.cn",
        "staff_no": "SIM-S005",
        "full_name": "周若曦",
        "class_code": "SIM-2024-AI-01",
        "dorm_building": "英华苑",
        "dorm_room": "202",
        "phone_mock": "13800000005",
    },
)

_TEACHERS: tuple[dict, ...] = (
    {
        "email": "teacher1@ynufe.edu.cn",
        "staff_no": "SIM-T001",
        "full_name": "张明远",
        "title": "教授",
        "college": "信息学院",
        "office_location": "博远楼A301",
        "phone_mock": "13900000001",
    },
    {
        "email": "teacher2@ynufe.edu.cn",
        "staff_no": "SIM-T002",
        "full_name": "刘慧敏",
        "title": "副教授",
        "college": "信息学院",
        "office_location": "博远楼A302",
        "phone_mock": "13900000002",
    },
    {
        "email": "teacher3@ynufe.edu.cn",
        "staff_no": "SIM-T003",
        "full_name": "孙建国",
        "title": "讲师",
        "college": "国际语言文化学院",
        "office_location": "外语楼C305",
        "phone_mock": "13900000003",
    },
)

_COURSES: tuple[dict, ...] = (
    {
        "course_code": "SIM-CS201",
        "course_name": "数据结构",
        "teacher_no": "SIM-T001",
        "class_code": "SIM-2024-CS-01",
        "weekday": 1,
        "start_time": "08:00",
        "end_time": "09:40",
        "location": "博远楼A201",
        "credits": "4.0",
    },
    {
        "course_code": "SIM-CS202",
        "course_name": "操作系统",
        "teacher_no": "SIM-T001",
        "class_code": "SIM-2024-CS-01",
        "weekday": 3,
        "start_time": "10:00",
        "end_time": "11:40",
        "location": "博远楼A202",
        "credits": "3.5",
    },
    {
        "course_code": "SIM-AI201",
        "course_name": "机器学习",
        "teacher_no": "SIM-T002",
        "class_code": "SIM-2024-AI-01",
        "weekday": 2,
        "start_time": "08:00",
        "end_time": "09:40",
        "location": "凌云楼B101",
        "credits": "4.0",
    },
    {
        "course_code": "SIM-AI202",
        "course_name": "深度学习",
        "teacher_no": "SIM-T002",
        "class_code": "SIM-2024-AI-01",
        "weekday": 4,
        "start_time": "14:00",
        "end_time": "15:40",
        "location": "凌云楼B102",
        "credits": "3.5",
    },
    {
        "course_code": "SIM-GE101",
        "course_name": "大学英语",
        "teacher_no": "SIM-T003",
        "class_code": None,
        "weekday": 5,
        "start_time": "08:00",
        "end_time": "09:40",
        "location": "外语楼C201",
        "credits": "2.0",
    },
    {
        "course_code": "SIM-GE102",
        "course_name": "体育",
        "teacher_no": "SIM-T003",
        "class_code": None,
        "weekday": 6,
        "start_time": "16:00",
        "end_time": "17:40",
        "location": "风雨操场",
        "credits": "1.0",
    },
)

_EXAMS: tuple[dict, ...] = (
    {
        "course_code": "SIM-CS201",
        "exam_name": "期末考试",
        "exam_date": date(2027, 1, 5),
        "start_time": "09:00",
        "end_time": "11:00",
        "location": "博远楼A201",
        "seat_rule": "学号顺序就座",
    },
    {
        "course_code": "SIM-CS202",
        "exam_name": "期末考试",
        "exam_date": date(2027, 1, 8),
        "start_time": "09:00",
        "end_time": "11:00",
        "location": "博远楼A202",
        "seat_rule": "学号顺序就座",
    },
    {
        "course_code": "SIM-AI201",
        "exam_name": "期末考试",
        "exam_date": date(2027, 1, 11),
        "start_time": "14:00",
        "end_time": "16:00",
        "location": "凌云楼B101",
        "seat_rule": "单人单桌",
    },
)

_ASSIGNMENTS: tuple[dict, ...] = (
    {
        "course_code": "SIM-CS201",
        "title": "课程设计一：线性表应用",
        "description": "实现线性表的插入、删除与查找，并提交实验报告（演示数据）。",
        "due_at": datetime(2026, 12, 20, 23, 59, tzinfo=UTC),
        "teacher_no": "SIM-T001",
        "class_code": "SIM-2024-CS-01",
    },
    {
        "course_code": "SIM-AI201",
        "title": "实验报告：分类模型对比",
        "description": "对比逻辑回归与决策树的分类效果，提交实验报告（演示数据）。",
        "due_at": datetime(2026, 12, 1, 23, 59, tzinfo=UTC),
        "teacher_no": "SIM-T002",
        "class_code": "SIM-2024-AI-01",
    },
)

# (作业标题, 学号, submission_status, 提交时间)
_SUBMISSIONS: tuple[tuple[str, str, str, datetime | None], ...] = (
    ("课程设计一：线性表应用", "SIM-S001", "submitted", datetime(2026, 12, 18, 20, 30, tzinfo=UTC)),
    ("课程设计一：线性表应用", "SIM-S002", "late", datetime(2026, 12, 22, 9, 10, tzinfo=UTC)),
    ("课程设计一：线性表应用", "SIM-S003", "missing", None),
    ("实验报告：分类模型对比", "SIM-S004", "submitted", datetime(2026, 11, 28, 16, 0, tzinfo=UTC)),
    ("实验报告：分类模型对比", "SIM-S005", "missing", None),
)

_SCHEDULES: tuple[dict, ...] = (
    {
        "staff_no": "SIM-S001",
        "schedule_type": "STUDY",
        "title": "复习：数据结构期末",
        "location": "图书馆三楼",
        "start_at": datetime(2026, 12, 13, 19, 0, tzinfo=UTC),
        "end_at": datetime(2026, 12, 13, 21, 0, tzinfo=UTC),
        "notes": "V1.1 演示日程（is_mock_data）",
    },
    {
        "staff_no": "SIM-S001",
        "schedule_type": "STUDY",
        "title": "复习：机器学习实验报告",
        "location": "凌云楼B101",
        "start_at": datetime(2026, 12, 15, 14, 0, tzinfo=UTC),
        "end_at": datetime(2026, 12, 15, 16, 0, tzinfo=UTC),
        "notes": "V1.1 演示日程（is_mock_data）",
    },
    {
        "staff_no": "SIM-S002",
        "schedule_type": "STUDY",
        "title": "复习：操作系统进程调度",
        "location": "图书馆二楼",
        "start_at": datetime(2026, 12, 14, 19, 0, tzinfo=UTC),
        "end_at": datetime(2026, 12, 14, 21, 0, tzinfo=UTC),
        "notes": "V1.1 演示日程（is_mock_data）",
    },
    {
        "staff_no": "SIM-S003",
        "schedule_type": "STUDY",
        "title": "补交：数据结构课程设计",
        "location": "博远楼A201",
        "start_at": datetime(2026, 12, 16, 9, 0, tzinfo=UTC),
        "end_at": datetime(2026, 12, 16, 11, 0, tzinfo=UTC),
        "notes": "V1.1 演示日程（is_mock_data）",
    },
    {
        "staff_no": "SIM-S004",
        "schedule_type": "STUDY",
        "title": "复习：深度学习反向传播",
        "location": "图书馆三楼",
        "start_at": datetime(2026, 12, 17, 19, 0, tzinfo=UTC),
        "end_at": datetime(2026, 12, 17, 21, 0, tzinfo=UTC),
        "notes": "V1.1 演示日程（is_mock_data）",
    },
    {
        "staff_no": "SIM-S005",
        "schedule_type": "STUDY",
        "title": "补交：机器学习实验报告",
        "location": "凌云楼B101",
        "start_at": datetime(2026, 12, 18, 14, 0, tzinfo=UTC),
        "end_at": datetime(2026, 12, 18, 16, 0, tzinfo=UTC),
        "notes": "V1.1 演示日程（is_mock_data）",
    },
    {
        "staff_no": "SIM-T001",
        "schedule_type": "TEACHING",
        "title": "备课：数据结构与操作系统",
        "location": "博远楼A301",
        "start_at": datetime(2026, 12, 13, 9, 0, tzinfo=UTC),
        "end_at": datetime(2026, 12, 13, 11, 0, tzinfo=UTC),
        "notes": "V1.1 演示日程（is_mock_data）",
    },
    {
        "staff_no": "SIM-T002",
        "schedule_type": "TEACHING",
        "title": "备课：机器学习与深度学习",
        "location": "博远楼A302",
        "start_at": datetime(2026, 12, 14, 14, 0, tzinfo=UTC),
        "end_at": datetime(2026, 12, 14, 16, 0, tzinfo=UTC),
        "notes": "V1.1 演示日程（is_mock_data）",
    },
    {
        "staff_no": "SIM-T003",
        "schedule_type": "TEACHING",
        "title": "备课：大学英语与体育",
        "location": "外语楼C305",
        "start_at": datetime(2026, 12, 15, 9, 0, tzinfo=UTC),
        "end_at": datetime(2026, 12, 15, 11, 0, tzinfo=UTC),
        "notes": "V1.1 演示日程（is_mock_data）",
    },
)

# (演示公告/FAQ 规格)
# notices/faqs 表没有 is_mock_data 列，演示身份改用固定 uuid5 主键表达：同一租户同一
# slug 恒定，force 清理与幂等 upsert 可精确命中；真实数据由 uuid4 自增主键生成，
# 不会与之冲突，因此重复执行只会刷新演示行、不覆盖真实行。
_DEMO_NOTICES: tuple[dict, ...] = (
    {
        "slug": "library-extended-hours",
        "title": "图书馆期末复习期间延长开放时间",
        "category": "综合通知",
        "is_pinned": True,
        "content": (
            "为方便同学复习，图书馆自即日起延长开放时间：周一至周日 07:30-23:00，"
            "其中 22:00 后仅开放二楼自习区。请携带校园卡刷卡入馆，离馆前带走个人物品。"
        ),
    },
    {
        "slug": "dorm-safety-inspection",
        "title": "学生宿舍安全卫生专项检查安排",
        "category": "生活服务",
        "is_pinned": False,
        "content": (
            "后勤保障处将于本周三至周五 09:00-17:00 对荟华苑、英华苑开展安全卫生抽查，"
            "重点检查违规电器与消防通道占用。检查结果在宿舍管理系统公示，请提前整理宿舍。"
        ),
    },
    {
        "slug": "scholarship-application",
        "title": "2026 年度国家奖学金评选工作启动",
        "category": "奖助政策",
        "is_pinned": False,
        "content": (
            "2026 年度国家奖学金评选即日起启动，申请材料包含成绩单、个人陈述与获奖证明，"
            "请在 12 月 20 日前提交至学院学生工作办公室，逾期视为放弃。评审结果于次月初公示。"
        ),
    },
)

_DEMO_FAQS: tuple[dict, ...] = (
    {
        "slug": "student-card-reissue",
        "category": "教务处",
        "question": "学生证丢失后如何补办？",
        "answer": (
            "携带身份证到学生处学籍科填写补办申请，缴纳 10 元工本费，3 个工作日后领取新证；"
            "补办期间可申请临时校园卡用于门禁与借阅。"
        ),
    },
    {
        "slug": "transcript-application",
        "category": "教务处",
        "question": "如何开具在读证明或成绩单？",
        "answer": (
            "登录教务系统提交申请后到教务处一楼服务窗口领取，或在自助打印机刷校园卡打印；"
            "纸质盖章版需到窗口办理，当场可取。"
        ),
    },
    {
        "slug": "dorm-repair-order",
        "category": "后勤保障",
        "question": "宿舍设施损坏如何报修？",
        "answer": (
            "在校园助手提交报修单并填写宿舍号、故障描述，后勤维修中心 24 小时内响应；"
            "涉及水电安全的紧急故障可直接联系楼栋管理员。"
        ),
    },
)

_DEMO_CONTENT_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://campusmind.local/demo-content")
# 演示公告/FAQ 的发布者/创建者：演示教师账号（SIM-T001）
_DEMO_CONTENT_AUTHOR_NO = "SIM-T001"

# 用户删除前的外部引用检查。(模型, 用户列, 可选的 mock 列，仅当该列 IS FALSE 时计为引用)
_REFERENCE_CHECKS: tuple[tuple[type, str, str | None], ...] = (
    (Conversation, "user_id", None),
    (ServiceGuide, "created_by", None),
    (Faq, "created_by", None),
    (KnowledgeDocument, "uploaded_by", None),
    (Notice, "author_id", None),
    (ServiceRequest, "requester_id", None),
    (ServiceRequest, "assignee_id", None),
    (ServiceRequest, "assigned_by", None),
    (RoleApplication, "user_id", None),
    (AuditLog, "actor_id", None),
    (BusinessAssignment, "teacher_id", "is_mock_data"),
    (BusinessAssignmentSubmission, "student_id", "is_mock_data"),
    (BusinessRepairOrder, "student_id", "is_mock_data"),
    (BusinessNotification, "sender_id", "is_mock_data"),
    (BusinessNotificationRecipient, "recipient_user_id", None),
    (BusinessApplication, "user_id", "is_mock_data"),
)


def _parse_time(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _score(student_index: int, course_index: int) -> Decimal:
    return Decimal(str(72 + (student_index * 5 + course_index * 7) % 27))


def _gpa_point(score: Decimal) -> Decimal:
    for threshold, point in (
        (90, "4.00"),
        (85, "3.70"),
        (82, "3.30"),
        (78, "3.00"),
        (75, "2.70"),
        (72, "2.30"),
        (68, "2.00"),
        (64, "1.50"),
        (60, "1.00"),
    ):
        if score >= threshold:
            return Decimal(point)
    return Decimal("0.00")


async def _upsert(session: AsyncSession, model: type, lookup: dict, values: dict):
    """按自然键 upsert；命中即更新字段，未命中则插入。"""
    obj = (await session.execute(select(model).filter_by(**lookup))).scalars().first()
    if obj is None:
        obj = model(**{**lookup, **values})
        session.add(obj)
    else:
        for key, value in values.items():
            setattr(obj, key, value)
    await session.flush()
    return obj


def _demo_content_id(tenant_id: uuid.UUID, kind: str, slug: str) -> uuid.UUID:
    """演示公告/FAQ 的固定主键（uuid5）；同一租户同一 slug 恒定，便于幂等与清理。"""
    return uuid.uuid5(_DEMO_CONTENT_NAMESPACE, f"{tenant_id}:{kind}:{slug}")


async def _demo_user_ids(session: AsyncSession, tenant_id: uuid.UUID) -> list[uuid.UUID]:
    """演示账号 id：固定邮箱集合，且无个人档案或档案为演示档案。"""
    stmt = (
        select(User.id)
        .outerjoin(PersonalProfile, PersonalProfile.user_id == User.id)
        .where(
            User.tenant_id == tenant_id,
            User.email.in_(DEMO_EMAILS),
            or_(PersonalProfile.id.is_(None), PersonalProfile.is_mock_data.is_(True)),
        )
    )
    return list((await session.execute(stmt)).scalars().all())


async def _has_external_references(session: AsyncSession, user_id: uuid.UUID) -> bool:
    for model, user_column, mock_column in _REFERENCE_CHECKS:
        conditions = [getattr(model, user_column) == user_id]
        if mock_column:
            conditions.append(getattr(model, mock_column).is_(False))
        count = await session.scalar(select(func.count()).select_from(model).where(*conditions))
        if count:
            return True
    return False


async def _purge_demo(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """按 C-SEED@1 顺序清理本租户演示行；真实用户与非演示数据不动。"""
    demo_user_ids = await _demo_user_ids(session, tenant_id)

    # 演示公告/FAQ 以固定 uuid5 主键识别（表无 is_mock_data 列），先删除以解除对演示账号的引用
    await session.execute(
        delete(Notice).where(
            Notice.id.in_(
                [_demo_content_id(tenant_id, "notice", spec["slug"]) for spec in _DEMO_NOTICES]
            )
        )
    )
    await session.execute(
        delete(Faq).where(
            Faq.id.in_([_demo_content_id(tenant_id, "faq", spec["slug"]) for spec in _DEMO_FAQS])
        )
    )

    mock_notification_ids = select(BusinessNotification.id).where(
        BusinessNotification.tenant_id == tenant_id,
        BusinessNotification.is_mock_data.is_(True),
    )
    await session.execute(
        delete(BusinessNotificationRecipient).where(
            BusinessNotificationRecipient.tenant_id == tenant_id,
            BusinessNotificationRecipient.notification_id.in_(mock_notification_ids),
        )
    )
    for model in (
        BusinessNotification,
        BusinessAssignmentSubmission,
        BusinessAssignment,
        BusinessRepairOrder,
        BusinessApplication,
    ):
        await session.execute(
            delete(model).where(model.tenant_id == tenant_id, model.is_mock_data.is_(True))
        )
    if demo_user_ids:
        await session.execute(
            delete(PersonalSchedule).where(
                PersonalSchedule.tenant_id == tenant_id,
                PersonalSchedule.user_id.in_(demo_user_ids),
            )
        )
        await session.execute(
            delete(PersonalTask).where(
                PersonalTask.tenant_id == tenant_id, PersonalTask.user_id.in_(demo_user_ids)
            )
        )
    for model in (SimGrade, SimExam, SimCourseEnrollment, SimCourse, SimClass):
        await session.execute(
            delete(model).where(model.tenant_id == tenant_id, model.is_mock_data.is_(True))
        )

    for user_id in demo_user_ids:
        if await _has_external_references(session, user_id):
            continue
        await session.execute(delete(User).where(User.id == user_id))
    await session.flush()


async def seed_v11_demo(
    session: AsyncSession, *, tenant_id: uuid.UUID, force: bool = False
) -> dict[str, int]:
    """幂等写入 V1.1 演示数据；`force=True` 先清理演示行再重建（同一事务）。"""
    password = getattr(settings, "V11_DEMO_PASSWORD", DEMO_PASSWORD_FALLBACK)
    try:
        if force:
            await _purge_demo(session, tenant_id)

        users: dict[str, User] = {}
        for spec in _STUDENTS:
            users[spec["staff_no"]] = await _ensure_user(
                session, tenant_id, spec, role="STUDENT", password=password
            )
        for spec in _TEACHERS:
            users[spec["staff_no"]] = await _ensure_user(
                session, tenant_id, spec, role="TEACHER", password=password
            )

        classes: dict[str, SimClass] = {}
        for spec in _CLASSES:
            classes[spec["class_code"]] = await _upsert(
                session,
                SimClass,
                {"tenant_id": tenant_id, "class_code": spec["class_code"]},
                {
                    "class_name": spec["class_name"],
                    "college": spec["college"],
                    "major": spec["major"],
                    "grade": spec["grade"],
                    "head_teacher_id": users[spec["head_teacher_no"]].id,
                    "student_count": spec["student_count"],
                    "is_mock_data": True,
                },
            )

        courses: dict[str, SimCourse] = {}
        for spec in _COURSES:
            class_obj = classes.get(spec["class_code"]) if spec["class_code"] else None
            courses[spec["course_code"]] = await _upsert(
                session,
                SimCourse,
                {
                    "tenant_id": tenant_id,
                    "course_code": spec["course_code"],
                    "semester": SEMESTER,
                },
                {
                    "course_name": spec["course_name"],
                    "teacher_id": users[spec["teacher_no"]].id,
                    "class_id": class_obj.id if class_obj else None,
                    "weekday": spec["weekday"],
                    "start_time": _parse_time(spec["start_time"]),
                    "end_time": _parse_time(spec["end_time"]),
                    "location": spec["location"],
                    "credits": Decimal(spec["credits"]),
                    "is_mock_data": True,
                },
            )

        await _seed_profiles(session, tenant_id, users, classes, courses)
        await _seed_enrollments(session, tenant_id, users, courses)
        await _seed_grades(session, tenant_id, users, courses)
        await _seed_exams(session, tenant_id, courses)
        await _seed_assignments(session, tenant_id, users, classes, courses)
        await _seed_schedules(session, tenant_id, users)
        await _seed_notices_and_faqs(session, tenant_id, users[_DEMO_CONTENT_AUTHOR_NO].id)
        await _seed_agents(session, tenant_id)

        await session.commit()
    except Exception:
        await session.rollback()
        raise

    enrollments = sum(
        1
        for student in _STUDENTS
        for course in _COURSES
        if course["class_code"] in (None, student["class_code"])
    )
    return {
        "users": len(users),
        "students": len(_STUDENTS),
        "teachers": len(_TEACHERS),
        "profiles": len(_STUDENTS) + len(_TEACHERS),
        "classes": len(_CLASSES),
        "courses": len(_COURSES),
        "enrollments": enrollments,
        "grades": enrollments,
        "exams": len(_EXAMS),
        "assignments": len(_ASSIGNMENTS),
        "submissions": len(_SUBMISSIONS),
        "schedules": len(_SCHEDULES),
        "notices": len(_DEMO_NOTICES),
        "faqs": len(_DEMO_FAQS),
        "agents": len(agent_seed_rows()),
    }


async def _ensure_user(
    session: AsyncSession, tenant_id: uuid.UUID, spec: dict, *, role: str, password: str
) -> User:
    """按邮箱 ensure 账号；已存在的账号复用且不改密码（REQ-SEED-05）。"""
    user = (
        await session.execute(
            select(User).where(User.tenant_id == tenant_id, User.email == spec["email"])
        )
    ).scalars().first()
    if user is not None:
        return user
    user = User(
        tenant_id=tenant_id,
        email=spec["email"],
        display_name=spec["full_name"],
        campus_id_no=spec["staff_no"],
        department=spec.get("college"),
        password_hash=hash_password(password),
        role=role,
        status="ACTIVE",
    )
    session.add(user)
    await session.flush()
    return user


async def _get_profile(session: AsyncSession, user_id: uuid.UUID) -> PersonalProfile | None:
    return (
        await session.execute(
            select(PersonalProfile).where(PersonalProfile.user_id == user_id)
        )
    ).scalars().first()


async def _seed_profiles(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    users: dict[str, User],
    classes: dict[str, SimClass],
    courses: dict[str, SimCourse],
) -> None:
    for spec in _STUDENTS:
        user = users[spec["staff_no"]]
        class_obj = classes[spec["class_code"]]
        existing = await _get_profile(session, user.id)
        # 已有真实学号的档案不覆盖；注册默认档案（P1-07 建档）允许补全为演示档案
        if existing is not None and not existing.is_mock_data and existing.student_or_staff_no:
            continue
        await _upsert(
            session,
            PersonalProfile,
            {"user_id": user.id},
            {
                "tenant_id": tenant_id,
                "profile_type": "STUDENT",
                "full_name": spec["full_name"],
                "student_or_staff_no": spec["staff_no"],
                "college": class_obj.college,
                "major": class_obj.major,
                "grade": class_obj.grade,
                "class_name": class_obj.class_name,
                "class_id": class_obj.id,
                "dorm_building": spec["dorm_building"],
                "dorm_room": spec["dorm_room"],
                "teaching_courses": [],
                "has_disciplinary_penalty": False,
                "phone_mock": spec["phone_mock"],
                "bio": "V1.1 演示学生档案（is_mock_data）",
                "is_mock_data": True,
            },
        )

    for spec in _TEACHERS:
        user = users[spec["staff_no"]]
        existing = await _get_profile(session, user.id)
        if existing is not None and not existing.is_mock_data and existing.student_or_staff_no:
            continue
        taught = [c.course_name for c in courses.values() if c.teacher_id == user.id]
        await _upsert(
            session,
            PersonalProfile,
            {"user_id": user.id},
            {
                "tenant_id": tenant_id,
                "profile_type": "TEACHER",
                "full_name": spec["full_name"],
                "student_or_staff_no": spec["staff_no"],
                "college": spec["college"],
                "major": None,
                "grade": None,
                "class_name": None,
                "class_id": None,
                "dorm_building": None,
                "dorm_room": None,
                "title": spec["title"],
                "office_location": spec["office_location"],
                "teaching_courses": taught,
                "has_disciplinary_penalty": False,
                "phone_mock": spec["phone_mock"],
                "bio": "V1.1 演示教师档案（is_mock_data）",
                "is_mock_data": True,
            },
        )


async def _seed_enrollments(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    users: dict[str, User],
    courses: dict[str, SimCourse],
) -> None:
    for student in _STUDENTS:
        for course in _COURSES:
            if course["class_code"] not in (None, student["class_code"]):
                continue
            await _upsert(
                session,
                SimCourseEnrollment,
                {
                    "tenant_id": tenant_id,
                    "student_id": users[student["staff_no"]].id,
                    "course_id": courses[course["course_code"]].id,
                    "semester": SEMESTER,
                },
                {"status": "enrolled", "is_mock_data": True},
            )


async def _seed_grades(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    users: dict[str, User],
    courses: dict[str, SimCourse],
) -> None:
    for student_index, student in enumerate(_STUDENTS):
        for course_index, course in enumerate(_COURSES):
            if course["class_code"] not in (None, student["class_code"]):
                continue
            course_obj = courses[course["course_code"]]
            score = _score(student_index, course_index)
            credits = course_obj.credits or Decimal("0.0")
            await _upsert(
                session,
                SimGrade,
                {
                    "tenant_id": tenant_id,
                    "student_id": users[student["staff_no"]].id,
                    "course_id": course_obj.id,
                    "semester": SEMESTER,
                },
                {
                    "score": score,
                    "gpa_point": _gpa_point(score),
                    "credit_earned": credits if score >= 60 else Decimal("0.0"),
                    "is_mock_data": True,
                },
            )


async def _seed_exams(
    session: AsyncSession, tenant_id: uuid.UUID, courses: dict[str, SimCourse]
) -> None:
    for spec in _EXAMS:
        await _upsert(
            session,
            SimExam,
            {
                "tenant_id": tenant_id,
                "course_id": courses[spec["course_code"]].id,
                "exam_name": spec["exam_name"],
            },
            {
                "exam_date": spec["exam_date"],
                "start_time": _parse_time(spec["start_time"]),
                "end_time": _parse_time(spec["end_time"]),
                "location": spec["location"],
                "seat_rule": spec["seat_rule"],
                "is_mock_data": True,
            },
        )


async def _seed_assignments(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    users: dict[str, User],
    classes: dict[str, SimClass],
    courses: dict[str, SimCourse],
) -> None:
    assignment_ids: dict[str, uuid.UUID] = {}
    for spec in _ASSIGNMENTS:
        assignment = await _upsert(
            session,
            BusinessAssignment,
            {
                "tenant_id": tenant_id,
                "course_id": courses[spec["course_code"]].id,
                "title": spec["title"],
            },
            {
                "class_id": classes[spec["class_code"]].id,
                "teacher_id": users[spec["teacher_no"]].id,
                "description": spec["description"],
                "due_at": spec["due_at"],
                "status": "open",
                "is_mock_data": True,
            },
        )
        assignment_ids[spec["title"]] = assignment.id

    for title, staff_no, status, submitted_at in _SUBMISSIONS:
        await _upsert(
            session,
            BusinessAssignmentSubmission,
            {
                "tenant_id": tenant_id,
                "assignment_id": assignment_ids[title],
                "student_id": users[staff_no].id,
            },
            {
                "submission_status": status,
                "submitted_at": submitted_at,
                "score": None,
                "reminded_at": None,
                "is_mock_data": True,
            },
        )


async def _seed_schedules(
    session: AsyncSession, tenant_id: uuid.UUID, users: dict[str, User]
) -> None:
    for spec in _SCHEDULES:
        await _upsert(
            session,
            PersonalSchedule,
            {
                "tenant_id": tenant_id,
                "user_id": users[spec["staff_no"]].id,
                "title": spec["title"],
            },
            {
                "task_id": None,
                "schedule_type": spec["schedule_type"],
                "location": spec["location"],
                "start_at": spec["start_at"],
                "end_at": spec["end_at"],
                "status": "active",
                "notes": spec["notes"],
            },
        )


async def _seed_notices_and_faqs(
    session: AsyncSession, tenant_id: uuid.UUID, author_id: uuid.UUID
) -> None:
    """幂等写入演示公告与 FAQ（固定 uuid5 主键）；真实数据按自增主键，不会同名覆盖。"""
    for spec in _DEMO_NOTICES:
        notice_id = _demo_content_id(tenant_id, "notice", spec["slug"])
        notice = await session.get(Notice, notice_id)
        if notice is None:
            notice = Notice(id=notice_id, tenant_id=tenant_id)
            session.add(notice)
        notice.title = spec["title"]
        notice.content = spec["content"]
        notice.category = spec["category"]
        notice.status = "PUBLISHED"
        notice.is_pinned = spec["is_pinned"]
        notice.author_id = author_id

    for sort_order, spec in enumerate(_DEMO_FAQS):
        faq_id = _demo_content_id(tenant_id, "faq", spec["slug"])
        faq = await session.get(Faq, faq_id)
        if faq is None:
            faq = Faq(id=faq_id, tenant_id=tenant_id)
            session.add(faq)
        faq.category = spec["category"]
        faq.question = spec["question"]
        faq.answer = spec["answer"]
        faq.status = "PUBLISHED"
        faq.sort_order = sort_order
        faq.created_by = author_id

    await session.flush()


async def _seed_agents(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    fields = (
        "display_name",
        "duty_prompt",
        "tool_whitelist",
        "model_type",
        "allowed_roles",
        "enabled",
        "sort_order",
        "supported_intents",
    )
    for row in agent_seed_rows():
        await _upsert(
            session,
            AgentRegistry,
            {"tenant_id": tenant_id, "agent_key": row["agent_key"]},
            {field: row[field] for field in fields},
        )