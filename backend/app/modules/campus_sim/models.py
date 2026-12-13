"""campus_sim 模块 ORM 模型（V1.1_DATABASE_DESIGN.md §3.27~§3.37）。

基础教务 5 表（只依赖 tenants/users/自身）+ 业务实体 6 表（依赖 sim_*/users）。
business_* 的 task_id 为对 personal_tasks 的可空弱关联，按 R3-26 不声明外键；
个人档案 class_id → sim_classes 外键由迁移 0004 补建，不进本模块。
状态类列一律小写；非状态分类（notice_type/app_type）沿用大写值域。

`is_mock_data` 的 Python 端默认值为 False（P0-03：真实写入默认真实数据，演示行仅由
`seed_v11_demo` 显式写 True）；`server_default="true"` 保留以与迁移 0004 的既有 DDL
保持一致，避免无迁移的模型/库结构漂移——真实写入路径均由 ORM 显式生成该列值。
"""

import uuid
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class SimClass(Base):
    """模拟班级；学生班级归属经 personal_profiles.class_id 关联。"""

    __tablename__ = "sim_classes"
    __table_args__ = (
        Index("uq_sim_classes_tenant_code", "tenant_id", "class_code", unique=True),
        Index("idx_sim_classes_head_teacher", "head_teacher_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    class_code: Mapped[str] = mapped_column(String(64), nullable=False)
    class_name: Mapped[str] = mapped_column(String(128), nullable=False)
    college: Mapped[str | None] = mapped_column(String(128), nullable=True)
    major: Mapped[str | None] = mapped_column(String(128), nullable=True)
    grade: Mapped[str | None] = mapped_column(String(32), nullable=True)
    head_teacher_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    student_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    is_mock_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class SimCourse(Base):
    """模拟课程；weekday 1~7，供课表与时段冲突检测。"""

    __tablename__ = "sim_courses"
    __table_args__ = (
        Index(
            "uq_sim_courses_tenant_code_semester",
            "tenant_id",
            "course_code",
            "semester",
            unique=True,
        ),
        Index("idx_sim_courses_teacher", "teacher_id", "semester"),
        Index("idx_sim_courses_class", "class_id"),
        CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_sim_courses_weekday"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    course_code: Mapped[str] = mapped_column(String(64), nullable=False)
    course_name: Mapped[str] = mapped_column(String(128), nullable=False)
    teacher_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    class_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sim_classes.id", ondelete="SET NULL"), nullable=True
    )
    semester: Mapped[str] = mapped_column(String(32), nullable=False)
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    location: Mapped[str | None] = mapped_column(String(128), nullable=True)
    credits: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)
    is_mock_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class SimCourseEnrollment(Base):
    """模拟选课；唯一键含 semester，支持跨学期重修。"""

    __tablename__ = "sim_course_enrollments"
    __table_args__ = (
        Index(
            "uq_sim_enrollments_student_course_semester",
            "student_id",
            "course_id",
            "semester",
            unique=True,
        ),
        Index("idx_sim_enrollments_student", "student_id", "semester"),
        Index("idx_sim_enrollments_course", "course_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    course_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sim_courses.id", ondelete="CASCADE"), nullable=False
    )
    semester: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="enrolled", server_default="enrolled"
    )  # enrolled / dropped / completed
    is_mock_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class SimExam(Base):
    __tablename__ = "sim_exams"
    __table_args__ = (Index("idx_sim_exams_course_date", "course_id", "exam_date"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    course_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sim_courses.id", ondelete="CASCADE"), nullable=False
    )
    exam_name: Mapped[str] = mapped_column(String(128), nullable=False)
    exam_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    location: Mapped[str | None] = mapped_column(String(128), nullable=True)
    seat_rule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_mock_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class SimGrade(Base):
    """模拟成绩；has_disciplinary_penalty 已移至 personal_profiles（学生级属性）。"""

    __tablename__ = "sim_grades"
    __table_args__ = (
        Index(
            "uq_sim_grades_student_course_semester",
            "student_id",
            "course_id",
            "semester",
            unique=True,
        ),
        Index("idx_sim_grades_student", "student_id", "semester"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    course_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sim_courses.id", ondelete="CASCADE"), nullable=False
    )
    semester: Mapped[str] = mapped_column(String(32), nullable=False)
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    gpa_point: Mapped[Decimal | None] = mapped_column(Numeric(3, 2), nullable=True)
    credit_earned: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)
    is_mock_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class BusinessAssignment(Base):
    """模拟作业；仅有 course_id/class_id 时的班级可见性由此二者对齐。"""

    __tablename__ = "business_assignments"
    __table_args__ = (
        Index("idx_business_assignments_teacher", "teacher_id", "due_at"),
        Index("idx_business_assignments_class", "class_id", "due_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    course_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sim_courses.id", ondelete="SET NULL"), nullable=True
    )
    class_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sim_classes.id", ondelete="SET NULL"), nullable=True
    )
    teacher_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="open", server_default="open"
    )  # open / closed
    is_mock_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class BusinessAssignmentSubmission(Base):
    """模拟作业提交状态；assignment_id 指 business_assignments。"""

    __tablename__ = "business_assignment_submissions"
    __table_args__ = (
        Index(
            "uq_business_submissions_assignment_student",
            "assignment_id",
            "student_id",
            unique=True,
        ),
        Index("idx_business_submissions_student", "student_id", "submission_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    assignment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("business_assignments.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    submission_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="missing", server_default="missing"
    )  # submitted / missing / late / graded
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_mock_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class BusinessRepairOrder(Base):
    """模拟宿舍报修工单；唯一写入口为 confirm 执行器。"""

    __tablename__ = "business_repair_orders"
    __table_args__ = (
        Index("uq_repair_order_no", "tenant_id", "order_no", unique=True),
        Index(
            "uq_repair_orders_idem",
            "tenant_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("idx_repair_orders_student", "student_id", text("created_at DESC")),
        Index("idx_repair_orders_status", "tenant_id", "status"),
        Index("idx_repair_orders_task", "task_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    order_no: Mapped[str] = mapped_column(String(32), nullable=False)  # RP-YYYYMMDD-NNNN
    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    building: Mapped[str | None] = mapped_column(String(64), nullable=True)
    room: Mapped[str | None] = mapped_column(String(32), nullable=True)
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    preferred_time: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="submitted", server_default="submitted"
    )  # submitted / dispatched / completed / cancelled
    # 弱关联 personal_tasks，按 R3-26 不建 FK
    task_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_mock_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class BusinessNotification(Base):
    """模拟班级通知；recipient_user_ids 仅为发布时快照，不作权限依据（S-05）。"""

    __tablename__ = "business_notifications"
    __table_args__ = (
        Index(
            "uq_notifications_idem",
            "tenant_id",
            "sender_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index(
            "idx_notifications_class",
            "tenant_id",
            "target_class_id",
            "status",
            text("published_at DESC"),
        ),
        Index("idx_notifications_task", "task_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    sender_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    target_class_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sim_classes.id", ondelete="SET NULL"), nullable=True
    )
    course_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sim_courses.id", ondelete="SET NULL"), nullable=True
    )
    notice_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    recipient_user_ids: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    recipient_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # draft / published
    # 弱关联 personal_tasks，按 R3-26 不建 FK
    task_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_mock_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class BusinessNotificationRecipient(Base):
    """通知收件明细；recipient_user_id 是可见性唯一依据，read_at 单向写。"""

    __tablename__ = "business_notification_recipients"
    __table_args__ = (
        Index(
            "uq_notification_recipient",
            "notification_id",
            "recipient_user_id",
            unique=True,
        ),
        Index("idx_recipient_unread", "recipient_user_id", "read_at"),
        Index("idx_recipient_notification", "notification_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    notification_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("business_notifications.id", ondelete="CASCADE"), nullable=False
    )
    recipient_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # S-05 字段冻结：仅 created_at，无 updated_at
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BusinessApplication(Base):
    """模拟业务申请；eligibility_result 存奖学金资格核查快照。"""

    __tablename__ = "business_applications"
    __table_args__ = (
        Index(
            "uq_applications_idem",
            "tenant_id",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("idx_applications_user", "user_id", text("created_at DESC")),
        Index("idx_applications_task", "task_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    app_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    eligibility_result: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft", server_default="draft"
    )  # draft / preparing / submitted
    # 弱关联 personal_tasks，按 R3-26 不建 FK
    task_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_mock_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )