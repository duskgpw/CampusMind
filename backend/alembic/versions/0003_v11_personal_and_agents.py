"""v1.1 personal workspace + agent execution records + agent column extensions

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-11

表结构对齐 V1.1_DATABASE_DESIGN.md §四（一）（二）与 §八 8.2：
Personal 7 表 → agent_execution_records → agent_registry.allowed_roles →
agent_run_logs.personal_task_id（FK 指向已建 personal_tasks）。

personal_profiles.class_id 本迁移仅建 UUID NULL 普通列，外键由 0004 补建；
business_notification_recipients 不在本迁移。
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB

from app.core.config import settings

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VECTOR_DIM = settings.EMBEDDING_DIM


def upgrade() -> None:
    # ---- 3.19 personal_profiles ----
    op.create_table(
        "personal_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("profile_type", sa.String(length=20), nullable=False),
        sa.Column("full_name", sa.String(length=64), nullable=False),
        sa.Column("student_or_staff_no", sa.String(length=64), nullable=True),
        sa.Column("college", sa.String(length=128), nullable=True),
        sa.Column("major", sa.String(length=128), nullable=True),
        sa.Column("grade", sa.String(length=32), nullable=True),
        sa.Column("class_name", sa.String(length=64), nullable=True),
        # 0004 补建 fk_personal_profiles_class_id，本迁移禁止引用 sim_classes
        sa.Column("class_id", sa.Uuid(), nullable=True),
        sa.Column("dorm_building", sa.String(length=64), nullable=True),
        sa.Column("dorm_room", sa.String(length=32), nullable=True),
        sa.Column("title", sa.String(length=64), nullable=True),
        sa.Column("office_location", sa.String(length=128), nullable=True),
        sa.Column(
            "teaching_courses",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "has_disciplinary_penalty",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("phone_mock", sa.String(length=32), nullable=True),
        sa.Column("bio", sa.Text(), nullable=True),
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
    op.create_index("uq_personal_profiles_user", "personal_profiles", ["user_id"], unique=True)
    op.create_index(
        "idx_personal_profiles_tenant_type", "personal_profiles", ["tenant_id", "profile_type"]
    )

    # ---- 3.20 personal_preferences ----
    op.create_table(
        "personal_preferences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("pref_category", sa.String(length=32), nullable=False),
        sa.Column("pref_key", sa.String(length=64), nullable=False),
        sa.Column("pref_value", JSONB(), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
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
        "uq_personal_prefs_user_key",
        "personal_preferences",
        ["user_id", "pref_category", "pref_key"],
        unique=True,
    )

    # ---- 3.21 personal_memories ----
    op.create_table(
        "personal_memories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("memory_type", sa.String(length=20), nullable=False),
        sa.Column("memory_source", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "is_confirmed", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("source_conversation_id", sa.Uuid(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["source_conversation_id"], ["conversations.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_personal_memories_user_type",
        "personal_memories",
        ["user_id", "memory_type", "is_confirmed"],
    )

    # ---- 3.22 personal_documents ----
    op.create_table(
        "personal_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column(
            "knowledge_scope",
            sa.String(length=20),
            nullable=False,
            server_default="PERSONAL",
        ),
        sa.Column("permission", sa.String(length=20), nullable=False, server_default="PRIVATE"),
        sa.Column("document_name", sa.String(length=255), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("file_ext", sa.String(length=16), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("file_hash_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column(
            "processing_status", sa.String(length=20), nullable=False, server_default="pending"
        ),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    # B-07 软删口径：未删除文档不得重复入库；软删后可重新上传同一文件
    op.create_index(
        "uq_personal_docs_owner_hash",
        "personal_documents",
        ["owner_id", "file_hash_sha256"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "idx_personal_docs_owner_status",
        "personal_documents",
        ["owner_id", "processing_status", sa.text("created_at DESC")],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "idx_personal_docs_owner_size",
        "personal_documents",
        ["owner_id", "file_size_bytes"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "idx_personal_docs_owner_deleted", "personal_documents", ["owner_id", "deleted_at"]
    )

    # ---- 3.23 personal_knowledge_chunks ----
    op.create_table(
        "personal_knowledge_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column(
            "metadata", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("embedding", Vector(VECTOR_DIM), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["personal_documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_personal_chunks_doc_idx",
        "personal_knowledge_chunks",
        ["document_id", "chunk_index"],
        unique=True,
    )
    op.create_index("idx_personal_chunks_owner", "personal_knowledge_chunks", ["owner_id"])
    # HNSW 与 0001 一致以显式 DDL 创建（参数同 idx_kb_chunks_embedding_hnsw）
    op.execute(
        "CREATE INDEX idx_personal_chunks_embedding_hnsw ON personal_knowledge_chunks "
        "USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )

    # ---- 3.24 personal_tasks ----
    op.create_table(
        "personal_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.Column("task_category", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("priority", sa.String(length=16), nullable=False, server_default="MEDIUM"),
        sa.Column("planned_start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("planned_end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pending_action_type", sa.String(length=64), nullable=True),
        sa.Column("pending_action_payload", JSONB(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("confirmation_nonce", sa.String(length=64), nullable=True),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("result_payload", JSONB(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversations.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_personal_tasks_user_status",
        "personal_tasks",
        ["user_id", "status", sa.text("created_at DESC")],
    )
    op.create_index(
        "uq_personal_tasks_idem",
        "personal_tasks",
        ["user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    # 支撑 reaper 扫描超时 running 任务（G-17）
    op.create_index(
        "idx_personal_tasks_running",
        "personal_tasks",
        ["updated_at"],
        postgresql_where=sa.text("status = 'running'"),
    )

    # ---- 3.25 personal_schedules ----
    op.create_table(
        "personal_schedules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("schedule_type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("location", sa.String(length=128), nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text(), nullable=True),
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
        sa.ForeignKeyConstraint(["task_id"], ["personal_tasks.id"], ondelete="SET NULL"),
        sa.CheckConstraint("end_at > start_at", name="ck_personal_schedules_time_range"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_personal_schedules_user_range",
        "personal_schedules",
        ["user_id", "status", "start_at", "end_at"],
    )

    # ---- 3.26 agent_execution_records ----
    op.create_table(
        "agent_execution_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("run_log_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("step_index", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("agent_key", sa.String(length=64), nullable=False),
        sa.Column("tool_name", sa.String(length=64), nullable=True),
        sa.Column("action_type", sa.String(length=20), nullable=False),
        sa.Column(
            "input_summary", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "permission_passed", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("user_confirmed", sa.Boolean(), nullable=True),
        sa.Column("verification_passed", sa.Boolean(), nullable=True),
        sa.Column(
            "output_summary", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["personal_tasks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["run_log_id"], ["agent_run_logs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversations.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_agent_exec_user_created",
        "agent_execution_records",
        ["user_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_agent_exec_task", "agent_execution_records", ["task_id", "step_index"]
    )

    # ---- 3.17 / 3.18 扩列（须在 personal_tasks 建表之后）----
    op.add_column(
        "agent_registry",
        sa.Column(
            "allowed_roles",
            JSONB(),
            nullable=False,
            server_default=sa.text("'[\"STUDENT\", \"TEACHER\", \"ADMIN\"]'::jsonb"),
        ),
    )
    op.add_column("agent_run_logs", sa.Column("personal_task_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_agent_run_logs_personal_task",
        "agent_run_logs",
        "personal_tasks",
        ["personal_task_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_agent_run_logs_personal_task", "agent_run_logs", type_="foreignkey")
    op.drop_column("agent_run_logs", "personal_task_id")
    op.drop_column("agent_registry", "allowed_roles")

    op.execute("DROP INDEX IF EXISTS idx_personal_chunks_embedding_hnsw")
    op.drop_table("agent_execution_records")
    op.drop_table("personal_schedules")
    op.drop_table("personal_tasks")
    op.drop_table("personal_knowledge_chunks")
    op.drop_table("personal_documents")
    op.drop_table("personal_memories")
    op.drop_table("personal_preferences")
    op.drop_table("personal_profiles")