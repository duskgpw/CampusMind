"""v1.1 campus_sim base tables + personal_profiles.class_id FK + business entities

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-11

表结构对齐 V1.1_DATABASE_DESIGN.md §四（三）与 §八 8.3：
① 基础教务 5 表（sim_classes → sim_courses → sim_course_enrollments → sim_exams → sim_grades，
   只依赖 tenants/users，不含任何 personal_* 外键）
② 补建 personal_profiles.class_id → sim_classes 外键（此时 sim_classes 已存在）
③ 业务实体 6 表（business_assignments → submissions → repair_orders → notifications
   → notification_recipients → applications；task_id 为可空弱关联，不建 FK）

downgrade() 严格逆序释放，含 drop_constraint(fk_personal_profiles_class_id)。
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ---- ① 3.27 sim_classes ----
    op.create_table(
        "sim_classes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("class_code", sa.String(length=64), nullable=False),
        sa.Column("class_name", sa.String(length=128), nullable=False),
        sa.Column("college", sa.String(length=128), nullable=True),
        sa.Column("major", sa.String(length=128), nullable=True),
        sa.Column("grade", sa.String(length=32), nullable=True),
        sa.Column("head_teacher_id", sa.Uuid(), nullable=True),
        sa.Column("student_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "is_mock_data", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["head_teacher_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_sim_classes_tenant_code", "sim_classes", ["tenant_id", "class_code"], unique=True
    )
    op.create_index("idx_sim_classes_head_teacher", "sim_classes", ["head_teacher_id"])

    # ---- 3.28 sim_courses ----
    op.create_table(
        "sim_courses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("course_code", sa.String(length=64), nullable=False),
        sa.Column("course_name", sa.String(length=128), nullable=False),
        sa.Column("teacher_id", sa.Uuid(), nullable=True),
        sa.Column("class_id", sa.Uuid(), nullable=True),
        sa.Column("semester", sa.String(length=32), nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.Column("start_time", sa.TIME(), nullable=False),
        sa.Column("end_time", sa.TIME(), nullable=False),
        sa.Column("location", sa.String(length=128), nullable=True),
        sa.Column("credits", sa.Numeric(precision=3, scale=1), nullable=True),
        sa.Column(
            "is_mock_data", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["class_id"], ["sim_classes.id"], ondelete="SET NULL"),
        sa.CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_sim_courses_weekday"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_sim_courses_tenant_code_semester",
        "sim_courses",
        ["tenant_id", "course_code", "semester"],
        unique=True,
    )
    op.create_index("idx_sim_courses_teacher", "sim_courses", ["teacher_id", "semester"])
    op.create_index("idx_sim_courses_class", "sim_courses", ["class_id"])

    # ---- 3.29 sim_course_enrollments ----
    op.create_table(
        "sim_course_enrollments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("semester", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="enrolled"),
        sa.Column(
            "is_mock_data", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["course_id"], ["sim_courses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    # R3-25：唯一键含 semester，支持跨学期重修
    op.create_index(
        "uq_sim_enrollments_student_course_semester",
        "sim_course_enrollments",
        ["student_id", "course_id", "semester"],
        unique=True,
    )
    op.create_index(
        "idx_sim_enrollments_student", "sim_course_enrollments", ["student_id", "semester"]
    )
    op.create_index("idx_sim_enrollments_course", "sim_course_enrollments", ["course_id"])

    # ---- 3.30 sim_exams ----
    op.create_table(
        "sim_exams",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("exam_name", sa.String(length=128), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column("start_time", sa.TIME(), nullable=False),
        sa.Column("end_time", sa.TIME(), nullable=False),
        sa.Column("location", sa.String(length=128), nullable=True),
        sa.Column("seat_rule", sa.String(length=64), nullable=True),
        sa.Column(
            "is_mock_data", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["course_id"], ["sim_courses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_sim_exams_course_date", "sim_exams", ["course_id", "exam_date"])

    # ---- 3.31 sim_grades ----
    op.create_table(
        "sim_grades",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("semester", sa.String(length=32), nullable=False),
        sa.Column("score", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("gpa_point", sa.Numeric(precision=3, scale=2), nullable=True),
        sa.Column("credit_earned", sa.Numeric(precision=3, scale=1), nullable=True),
        sa.Column(
            "is_mock_data", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["course_id"], ["sim_courses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_sim_grades_student_course_semester",
        "sim_grades",
        ["student_id", "course_id", "semester"],
        unique=True,
    )
    op.create_index("idx_sim_grades_student", "sim_grades", ["student_id", "semester"])

    # ---- ② 补外键：personal_profiles.class_id → sim_classes ----
    op.create_foreign_key(
        "fk_personal_profiles_class_id",
        "personal_profiles",
        "sim_classes",
        ["class_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # ---- ③ 3.32 business_assignments ----
    op.create_table(
        "business_assignments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=True),
        sa.Column("class_id", sa.Uuid(), nullable=True),
        sa.Column("teacher_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column(
            "is_mock_data", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["course_id"], ["sim_courses.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["class_id"], ["sim_classes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["teacher_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_business_assignments_teacher", "business_assignments", ["teacher_id", "due_at"]
    )
    op.create_index(
        "idx_business_assignments_class", "business_assignments", ["class_id", "due_at"]
    )

    # ---- 3.33 business_assignment_submissions ----
    op.create_table(
        "business_assignment_submissions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("assignment_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column(
            "submission_status",
            sa.String(length=20),
            nullable=False,
            server_default="missing",
        ),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "is_mock_data", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["assignment_id"], ["business_assignments.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_business_submissions_assignment_student",
        "business_assignment_submissions",
        ["assignment_id", "student_id"],
        unique=True,
    )
    op.create_index(
        "idx_business_submissions_student",
        "business_assignment_submissions",
        ["student_id", "submission_status"],
    )

    # ---- 3.34 business_repair_orders ----
    op.create_table(
        "business_repair_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("order_no", sa.String(length=32), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("building", sa.String(length=64), nullable=True),
        sa.Column("room", sa.String(length=32), nullable=True),
        sa.Column("category", sa.String(length=32), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("preferred_time", sa.String(length=64), nullable=True),
        sa.Column("contact_phone", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="submitted"),
        # 弱关联 personal_tasks，按 R3-26 不建 FK
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "is_mock_data", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_repair_order_no", "business_repair_orders", ["tenant_id", "order_no"], unique=True
    )
    op.create_index(
        "uq_repair_orders_idem",
        "business_repair_orders",
        ["tenant_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "idx_repair_orders_student",
        "business_repair_orders",
        ["student_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_repair_orders_status", "business_repair_orders", ["tenant_id", "status"]
    )
    op.create_index("idx_repair_orders_task", "business_repair_orders", ["task_id"])

    # ---- 3.35 business_notifications ----
    op.create_table(
        "business_notifications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("sender_id", sa.Uuid(), nullable=False),
        sa.Column("target_class_id", sa.Uuid(), nullable=True),
        sa.Column("course_id", sa.Uuid(), nullable=True),
        # 非状态分类枚举沿用大写值域：CLASS_NOTICE / ASSIGNMENT_REMINDER
        sa.Column("notice_type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "recipient_user_ids",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "recipient_count", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        # 弱关联 personal_tasks，按 R3-26 不建 FK
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "is_mock_data", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sender_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_class_id"], ["sim_classes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["course_id"], ["sim_courses.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_notifications_idem",
        "business_notifications",
        ["tenant_id", "sender_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "idx_notifications_class",
        "business_notifications",
        ["tenant_id", "target_class_id", "status", sa.text("published_at DESC")],
    )
    op.create_index("idx_notifications_task", "business_notifications", ["task_id"])

    # ---- 3.36 business_notification_recipients（S-05：仅 created_at，无 updated_at） ----
    op.create_table(
        "business_notification_recipients",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("notification_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_user_id", sa.Uuid(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["notification_id"], ["business_notifications.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["recipient_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_notification_recipient",
        "business_notification_recipients",
        ["notification_id", "recipient_user_id"],
        unique=True,
    )
    op.create_index(
        "idx_recipient_unread",
        "business_notification_recipients",
        ["recipient_user_id", "read_at"],
    )
    op.create_index(
        "idx_recipient_notification",
        "business_notification_recipients",
        ["notification_id"],
    )

    # ---- 3.37 business_applications ----
    op.create_table(
        "business_applications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        # 非状态分类枚举沿用大写值域：SCHOLARSHIP_CHECK / OTHER
        sa.Column("app_type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column(
            "eligibility_result",
            JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="draft"),
        # 弱关联 personal_tasks，按 R3-26 不建 FK
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "is_mock_data", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_applications_idem",
        "business_applications",
        ["tenant_id", "user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "idx_applications_user",
        "business_applications",
        ["user_id", sa.text("created_at DESC")],
    )
    op.create_index("idx_applications_task", "business_applications", ["task_id"])


def downgrade() -> None:
    # ③ 业务实体逆序
    op.drop_table("business_applications")
    op.drop_table("business_notification_recipients")
    op.drop_table("business_notifications")
    op.drop_table("business_repair_orders")
    op.drop_table("business_assignment_submissions")
    op.drop_table("business_assignments")

    # ② 先释放 personal_profiles 对 sim_classes 的依赖
    op.drop_constraint("fk_personal_profiles_class_id", "personal_profiles", type_="foreignkey")

    # ① 基础教务逆序
    op.drop_table("sim_grades")
    op.drop_table("sim_exams")
    op.drop_table("sim_course_enrollments")
    op.drop_table("sim_courses")
    op.drop_table("sim_classes")