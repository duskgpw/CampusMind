"""个人私有知识库服务层（design.md C-PERSONAL-KB@1，V1.1_API_DESIGN.md §三.3）。

数据边界：owner 隔离。所有读写强制 `owner_id == current_user.id`（并附带 tenant_id），
按主键取资源但非本人一律 404，不泄露存在性。

配额预检：`count(*) + sum(file_size_bytes) WHERE owner_id = :uid AND deleted_at IS NULL`
（每人 50 份 / 200MB），必须在读取上传流之前完成；超限 429 且 0 落库、0 写盘。

存储路径：`${UPLOAD_DIR}/personal/{owner_id}/{uuid}.{ext}`，DB 仅保存相对路径。
删除为软删（`deleted_at`）并物理删除切片与磁盘原文件。
"""

import hashlib
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import and_, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import (
    AppError,
    BadRequestError,
    FileTooLargeError,
    NotFoundError,
    QuotaExceededError,
)
from app.core.config import settings
from app.models import PersonalDocument, PersonalKnowledgeChunk
from app.modules.personal.knowledge_tasks import enqueue_process_personal_document

logger = logging.getLogger("app.personal.knowledge_service")

PERSONAL_MAX_DOC_COUNT = 50
PERSONAL_MAX_TOTAL_BYTES = 200 * 1024 * 1024
_ALLOWED_EXTS = {"pdf", "docx", "txt", "md"}
_CHUNK_PREVIEW_LIMIT = 5


def _duplicate_submission() -> AppError:
    # 错误码表 §1.1：同 owner 同 file_hash（未软删）→ 409 DUPLICATE_SUBMISSION
    return AppError(
        "相同文件已上传，请勿重复提交",
        code="DUPLICATE_SUBMISSION",
        http_status=409,
    )


def _safe_file_name(file_name: str) -> str:
    """剥离客户端可能携带的路径片段，避免目录穿越。"""
    return Path(file_name.replace("\\", "/")).name


class PersonalKnowledgeService:
    def __init__(
        self, session: AsyncSession, tenant_id: str | uuid.UUID, owner_id: str | uuid.UUID
    ) -> None:
        self.session = session
        self.tenant_id = uuid.UUID(str(tenant_id))
        self.owner_id = uuid.UUID(str(owner_id))

    # ---------- 上传前置校验（均在读取文件流之前调用） ----------

    @staticmethod
    def validate_file_name(file_name: str) -> str:
        ext = Path(file_name).suffix.lstrip(".").lower()
        if ext not in _ALLOWED_EXTS:
            raise BadRequestError("仅支持 pdf / docx / txt / md 格式的文档")
        return ext

    @staticmethod
    def ensure_file_size(size_bytes: int | None) -> None:
        if size_bytes is None:
            return
        if size_bytes > settings.MAX_UPLOAD_MB * 1024 * 1024:
            raise FileTooLargeError(f"上传文档超过 {settings.MAX_UPLOAD_MB}MB 限制")

    async def precheck_quota(self) -> None:
        """配额预检：只统计未软删文档；超限立即失败，调用方尚未读取文件流。"""
        row = (
            await self.session.execute(
                select(
                    func.count(PersonalDocument.id),
                    func.coalesce(func.sum(PersonalDocument.file_size_bytes), 0),
                ).where(
                    PersonalDocument.owner_id == self.owner_id,
                    PersonalDocument.deleted_at.is_(None),
                )
            )
        ).one()
        doc_count, total_bytes = int(row[0]), int(row[1])
        if doc_count >= PERSONAL_MAX_DOC_COUNT:
            raise QuotaExceededError(
                f"个人文档数量已达上限（{PERSONAL_MAX_DOC_COUNT} 份），请删除后再上传"
            )
        if total_bytes >= PERSONAL_MAX_TOTAL_BYTES:
            raise QuotaExceededError(
                "个人文档总容量已达上限（200MB），请删除后再上传"
            )

    async def _current_total_bytes(self) -> int:
        total = (
            await self.session.execute(
                select(func.coalesce(func.sum(PersonalDocument.file_size_bytes), 0)).where(
                    PersonalDocument.owner_id == self.owner_id,
                    PersonalDocument.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        return int(total or 0)

    async def recheck_total_bytes(self, incoming_size: int) -> None:
        """读取文件流后的容量复检：``total_bytes + incoming_size`` 不得超过 200MB。

        预检发生在读流之前，仅判断当前总量；读入后按「读入后的目标总量」再判一次，
        堵住「预检通过但本次上传把总量顶破上限」的窗口，超限 413 且不落库、不写盘。
        """
        total_bytes = await self._current_total_bytes()
        if total_bytes + incoming_size > PERSONAL_MAX_TOTAL_BYTES:
            raise FileTooLargeError("个人文档总容量将超过 200MB 上限，请删除后再上传")

    # ---------- 文档 ----------

    async def _ensure_not_duplicate(self, file_hash: str) -> None:
        exists = (
            await self.session.execute(
                select(PersonalDocument.id).where(
                    PersonalDocument.owner_id == self.owner_id,
                    PersonalDocument.file_hash_sha256 == file_hash,
                    PersonalDocument.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            raise _duplicate_submission()

    async def _get_owned_document(self, document_id: str) -> PersonalDocument:
        try:
            doc_uuid = uuid.UUID(document_id)
        except ValueError as exc:
            raise NotFoundError("文档不存在") from exc
        document = (
            await self.session.execute(
                select(PersonalDocument).where(
                    PersonalDocument.id == doc_uuid,
                    PersonalDocument.owner_id == self.owner_id,
                    PersonalDocument.tenant_id == self.tenant_id,
                    PersonalDocument.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if document is None:
            raise NotFoundError("文档不存在")
        return document

    async def list_documents(
        self, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[PersonalDocument], int]:
        where = and_(
            PersonalDocument.owner_id == self.owner_id,
            PersonalDocument.tenant_id == self.tenant_id,
            PersonalDocument.deleted_at.is_(None),
        )
        total = (
            await self.session.execute(
                select(func.count()).select_from(PersonalDocument).where(where)
            )
        ).scalar_one()
        items = (
            await self.session.execute(
                select(PersonalDocument)
                .where(where)
                .order_by(PersonalDocument.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return list(items), total

    async def upload_document(
        self,
        *,
        file_bytes: bytes,
        file_name: str,
        title: str | None = None,
    ) -> PersonalDocument:
        safe_name = _safe_file_name(file_name) or "unknown"
        ext = self.validate_file_name(safe_name)
        self.ensure_file_size(len(file_bytes))
        if not file_bytes:
            raise BadRequestError("上传文件为空")
        await self.recheck_total_bytes(len(file_bytes))

        file_hash = hashlib.sha256(file_bytes).hexdigest()
        await self._ensure_not_duplicate(file_hash)

        storage_path = f"personal/{self.owner_id}/{uuid.uuid4().hex}.{ext}"
        abs_path = Path(settings.UPLOAD_DIR) / storage_path
        try:
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            abs_path.write_bytes(file_bytes)
        except OSError as exc:
            logger.warning("个人文档写盘失败 path=%s", abs_path, exc_info=True)
            raise AppError("文档保存失败，请稍后重试") from exc

        display_name = (title or Path(safe_name).stem or safe_name)[:255]
        document = PersonalDocument(
            tenant_id=self.tenant_id,
            owner_id=self.owner_id,
            document_name=display_name,
            file_name=safe_name[:255],
            file_ext=ext,
            file_size_bytes=len(file_bytes),
            file_hash_sha256=file_hash,
            storage_path=storage_path,
            processing_status="pending",
        )
        self.session.add(document)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            # 并发上传同 hash 时前置查重可能同时通过，DB 部分唯一索引为最终裁决
            await self.session.rollback()
            abs_path.unlink(missing_ok=True)
            raise _duplicate_submission() from exc
        except Exception:
            await self.session.rollback()
            abs_path.unlink(missing_ok=True)
            raise
        await self.session.refresh(document)

        try:
            await enqueue_process_personal_document(str(document.id))
        except Exception:
            # 文档已 pending 落库；投递失败可由使用者重新索引兜底
            logger.warning(
                "投递个人文档处理任务失败 document_id=%s", document.id, exc_info=True
            )
        return document

    async def get_document(
        self, document_id: str
    ) -> tuple[PersonalDocument, list[PersonalKnowledgeChunk]]:
        document = await self._get_owned_document(document_id)
        chunks = list(
            (
                await self.session.execute(
                    select(PersonalKnowledgeChunk)
                    .where(
                        PersonalKnowledgeChunk.document_id == document.id,
                        PersonalKnowledgeChunk.owner_id == self.owner_id,
                    )
                    .order_by(PersonalKnowledgeChunk.chunk_index)
                    .limit(_CHUNK_PREVIEW_LIMIT)
                )
            ).scalars().all()
        )
        return document, chunks

    async def delete_document(self, document_id: str) -> None:
        document = await self._get_owned_document(document_id)
        storage_path = document.storage_path

        # 物理删除切片，保留文档行并置 deleted_at（软删行不计配额、不可再按 id 访问）
        await self.session.execute(
            delete(PersonalKnowledgeChunk).where(
                PersonalKnowledgeChunk.document_id == document.id,
                PersonalKnowledgeChunk.owner_id == self.owner_id,
            )
        )
        document.deleted_at = datetime.now(UTC)
        await self.session.commit()

        # 磁盘原文件在事务提交后清理，避免回滚导致文件丢失
        abs_path = Path(settings.UPLOAD_DIR) / storage_path
        try:
            abs_path.unlink(missing_ok=True)
        except OSError:
            logger.warning(
                "删除个人文档磁盘文件失败 document_id=%s path=%s",
                document_id,
                abs_path,
                exc_info=True,
            )

    async def reindex_document(self, document_id: str) -> PersonalDocument:
        """同事务先删切片并重置状态，提交后重新投递 ARQ（切片由任务重建）。"""
        document = await self._get_owned_document(document_id)
        await self.session.execute(
            delete(PersonalKnowledgeChunk).where(
                PersonalKnowledgeChunk.document_id == document.id,
                PersonalKnowledgeChunk.owner_id == self.owner_id,
            )
        )
        document.processing_status = "pending"
        document.error_message = None
        document.chunk_count = 0
        document.indexed_at = None
        await self.session.commit()
        await self.session.refresh(document)

        try:
            await enqueue_process_personal_document(
                str(document.id), unique_suffix=uuid.uuid4().hex[:8]
            )
        except Exception:
            logger.warning(
                "投递个人文档重索引任务失败 document_id=%s", document.id, exc_info=True
            )
        return document