"""知识库管理服务层（API_SPECIFICATION.md §7.2）。

写操作审计经 AuditService.log 在调用方事务内写入（不自行 commit）；
上传/重索引任务投递失败仅记日志（文档保持 PENDING，可人工重索引兜底）。
"""

import hashlib
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import BadRequestError, FileTooLargeError, NotFoundError
from app.core.config import settings
from app.models import KnowledgeCategory, KnowledgeChunk, KnowledgeDocument
from app.modules.audit.service import AuditService
from app.modules.knowledge.parsers import (
    InvalidContentTypeError,
    validate_magic_bytes,
)
from app.modules.knowledge.schemas import (
    KnowledgeCategoryCreate,
    KnowledgeCategoryUpdate,
    KnowledgeDocumentUpdate,
)
from app.modules.knowledge.tasks import enqueue_process_document

logger = logging.getLogger("app.knowledge.service")

_ALLOWED_EXTS = {"pdf", "docx", "txt", "md"}
_CHUNK_PREVIEW_LIMIT = 5
_UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1MiB 分块读取，累计超限即中止（S-M2/S-M7）


async def read_upload_limited(file: UploadFile, *, max_bytes: int) -> bytes:
    """分块读取上传流并在累计超限前中断，不依赖 UploadFile.size。"""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_UPLOAD_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise FileTooLargeError(
                f"上传文档超过 {max_bytes // (1024 * 1024)}MB 限制"
            )
        chunks.append(chunk)
    return b"".join(chunks)


class KnowledgeService:
    def __init__(self, session: AsyncSession, tenant_id: str) -> None:
        self.session = session
        self.tenant_id = tenant_id

    # ---------- 分类 ----------

    async def _get_category(self, category_id: str) -> KnowledgeCategory:
        category = (
            await self.session.execute(
                select(KnowledgeCategory).where(
                    KnowledgeCategory.id == uuid.UUID(category_id),
                    KnowledgeCategory.tenant_id == uuid.UUID(self.tenant_id),
                )
            )
        ).scalar_one_or_none()
        if category is None:
            raise NotFoundError("知识分类不存在")
        return category

    async def _ensure_code_free(self, code: str) -> None:
        exists = (
            await self.session.execute(
                select(KnowledgeCategory.id).where(
                    KnowledgeCategory.tenant_id == uuid.UUID(self.tenant_id),
                    KnowledgeCategory.code == code,
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            raise BadRequestError(f"分类编码已存在：{code}")

    async def list_categories(self) -> list[KnowledgeCategory]:
        result = await self.session.execute(
            select(KnowledgeCategory)
            .where(KnowledgeCategory.tenant_id == uuid.UUID(self.tenant_id))
            .order_by(KnowledgeCategory.sort_order, KnowledgeCategory.created_at)
        )
        return list(result.scalars().all())

    async def create_category(
        self,
        payload: KnowledgeCategoryCreate,
        *,
        actor_id: str,
        ip_address: str | None,
    ) -> KnowledgeCategory:
        await self._ensure_code_free(payload.code)
        category = KnowledgeCategory(
            tenant_id=uuid.UUID(self.tenant_id),
            name=payload.name,
            code=payload.code,
            sort_order=payload.sort_order,
            description=payload.description,
        )
        self.session.add(category)
        await self.session.flush()
        await AuditService(self.session).log(
            actor_id=actor_id,
            action="KNOWLEDGE_CATEGORY_CREATE",
            target_type="knowledge_category",
            target_id=str(category.id),
            detail={"name": payload.name, "code": payload.code},
            ip_address=ip_address,
        )
        await self.session.commit()
        return category

    async def update_category(
        self,
        category_id: str,
        payload: KnowledgeCategoryUpdate,
        *,
        actor_id: str,
        ip_address: str | None,
    ) -> KnowledgeCategory:
        category = await self._get_category(category_id)
        if payload.code is not None and payload.code != category.code:
            await self._ensure_code_free(payload.code)
            category.code = payload.code
        if payload.name is not None:
            category.name = payload.name
        if payload.sort_order is not None:
            category.sort_order = payload.sort_order
        if payload.description is not None:
            category.description = payload.description
        await AuditService(self.session).log(
            actor_id=actor_id,
            action="KNOWLEDGE_CATEGORY_UPDATE",
            target_type="knowledge_category",
            target_id=str(category.id),
            detail={"name": category.name, "code": category.code},
            ip_address=ip_address,
        )
        await self.session.commit()
        return category

    async def delete_category(
        self, category_id: str, *, actor_id: str, ip_address: str | None
    ) -> None:
        category = await self._get_category(category_id)
        detail = {"name": category.name, "code": category.code}
        await self.session.delete(category)  # 关联文档 category_id 由外键 SET NULL 处理
        await AuditService(self.session).log(
            actor_id=actor_id,
            action="KNOWLEDGE_CATEGORY_DELETE",
            target_type="knowledge_category",
            target_id=category_id,
            detail=detail,
            ip_address=ip_address,
        )
        await self.session.commit()

    # ---------- 文档 ----------

    async def _get_document(self, document_id: str) -> KnowledgeDocument:
        document = (
            await self.session.execute(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.id == uuid.UUID(document_id),
                    KnowledgeDocument.tenant_id == uuid.UUID(self.tenant_id),
                )
            )
        ).scalar_one_or_none()
        if document is None:
            raise NotFoundError("文档不存在")
        return document

    async def list_documents(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        category_id: str | None = None,
        processing_status: str | None = None,
        effective_status: str | None = None,
        keyword: str | None = None,
    ) -> tuple[list[KnowledgeDocument], int]:
        conditions = [KnowledgeDocument.tenant_id == uuid.UUID(self.tenant_id)]
        if category_id is not None:
            conditions.append(
                KnowledgeDocument.category_id == uuid.UUID(category_id)
            )
        if processing_status is not None:
            conditions.append(KnowledgeDocument.processing_status == processing_status)
        if effective_status is not None:
            conditions.append(KnowledgeDocument.effective_status == effective_status)
        if keyword:
            like = f"%{keyword}%"
            conditions.append(
                or_(
                    KnowledgeDocument.title.ilike(like),
                    KnowledgeDocument.file_name.ilike(like),
                )
            )
        where = and_(*conditions)

        total = (
            await self.session.execute(
                select(func.count()).select_from(KnowledgeDocument).where(where)
            )
        ).scalar_one()
        items = (
            await self.session.execute(
                select(KnowledgeDocument)
                .where(where)
                .order_by(KnowledgeDocument.created_at.desc())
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
        title: str,
        category_id: str | None,
        source_url: str | None,
        publisher: str | None,
        published_at,
        effective_status: str,
        expires_at,
        uploaded_by: str,
        ip_address: str | None,
    ) -> KnowledgeDocument:
        ext = Path(file_name).suffix.lstrip(".").lower()
        if ext not in _ALLOWED_EXTS:
            raise BadRequestError("仅支持 pdf / docx / txt / md 格式的文档")
        try:
            validate_magic_bytes(file_bytes, ext)
        except InvalidContentTypeError as exc:
            raise BadRequestError(str(exc)) from exc
        max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
        if len(file_bytes) > max_bytes:
            raise FileTooLargeError(
                f"上传文档超过 {settings.MAX_UPLOAD_MB}MB 限制"
            )
        if category_id is not None:
            await self._get_category(category_id)

        storage_path = f"{datetime.now(UTC):%Y/%m}/{uuid.uuid4().hex}.{ext}"
        abs_path = Path(settings.UPLOAD_DIR) / storage_path
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_bytes(file_bytes)

        document = KnowledgeDocument(
            tenant_id=uuid.UUID(self.tenant_id),
            category_id=uuid.UUID(category_id) if category_id else None,
            title=title,
            file_name=file_name,
            file_ext=ext,
            file_size_bytes=len(file_bytes),
            file_hash_sha256=hashlib.sha256(file_bytes).hexdigest(),
            storage_path=storage_path,
            source_url=source_url,
            publisher=publisher,
            published_at=published_at,
            expires_at=expires_at,
            processing_status="PENDING",
            effective_status=effective_status,
            uploaded_by=uuid.UUID(uploaded_by),
        )
        self.session.add(document)
        await AuditService(self.session).log(
            actor_id=uploaded_by,
            action="DOC_UPLOAD",
            target_type="document",
            target_id=None,
            detail={
                "title": title,
                "file_name": file_name,
                "file_size_bytes": len(file_bytes),
            },
            ip_address=ip_address,
        )
        await self.session.commit()
        await self.session.refresh(document)

        try:
            await enqueue_process_document(str(document.id))
        except Exception:
            # 文档已 PENDING 落库；投递失败可由管理员手动重索引兜底
            logger.warning(
                "投递 ARQ 任务失败 document_id=%s", document.id, exc_info=True
            )
        return document

    async def get_document(
        self, document_id: str
    ) -> tuple[KnowledgeDocument, list[KnowledgeChunk]]:
        document = await self._get_document(document_id)
        chunks = list(
            (
                await self.session.execute(
                    select(KnowledgeChunk)
                    .where(KnowledgeChunk.document_id == document.id)
                    .order_by(KnowledgeChunk.chunk_index)
                    .limit(_CHUNK_PREVIEW_LIMIT)
                )
            ).scalars().all()
        )
        return document, chunks

    async def update_document(
        self,
        document_id: str,
        payload: KnowledgeDocumentUpdate,
        *,
        actor_id: str,
        ip_address: str | None,
    ) -> KnowledgeDocument:
        document = await self._get_document(document_id)
        old_effective_status = document.effective_status

        if payload.title is not None:
            document.title = payload.title
        if payload.category_id is not None:
            await self._get_category(str(payload.category_id))
            document.category_id = payload.category_id
        if payload.source_url is not None:
            document.source_url = payload.source_url
        if payload.publisher is not None:
            document.publisher = payload.publisher
        if payload.published_at is not None:
            document.published_at = payload.published_at
        if payload.expires_at is not None:
            document.expires_at = payload.expires_at
        if payload.effective_status is not None:
            # 业务有效状态即时生效，无需重跑向量
            document.effective_status = payload.effective_status

        action = (
            "DOC_EFFECTIVE_CHANGE"
            if payload.effective_status is not None
            and payload.effective_status != old_effective_status
            else "DOC_UPDATE"
        )
        await AuditService(self.session).log(
            actor_id=actor_id,
            action=action,
            target_type="document",
            target_id=str(document.id),
            detail={
                "effective_status": document.effective_status,
                "title": document.title,
            },
            ip_address=ip_address,
        )
        await self.session.commit()
        await self.session.refresh(document)
        return document

    async def reindex_document(
        self, document_id: str, *, actor_id: str, ip_address: str | None
    ) -> KnowledgeDocument:
        document = await self._get_document(document_id)
        document.processing_status = "PENDING"
        document.error_message = None
        await AuditService(self.session).log(
            actor_id=actor_id,
            action="DOC_REINDEX",
            target_type="document",
            target_id=str(document.id),
            detail={"title": document.title},
            ip_address=ip_address,
        )
        await self.session.commit()
        # commit 后对象过期，接口层序列化会触发懒加载；显式刷新避免 MissingGreenlet
        await self.session.refresh(document)
        try:
            await enqueue_process_document(
                str(document.id), unique_suffix=uuid.uuid4().hex[:8]
            )
        except Exception:
            logger.warning(
                "投递 ARQ 重索引任务失败 document_id=%s", document.id, exc_info=True
            )
        return document

    async def reindex_all(self, *, actor_id: str, ip_address: str | None) -> int:
        """一键重索引当前租户全部业务有效（ACTIVE）文档（更换 Embedding 模型时使用）。"""
        documents = list(
            (
                await self.session.execute(
                    select(KnowledgeDocument).where(
                        KnowledgeDocument.tenant_id == uuid.UUID(self.tenant_id),
                        KnowledgeDocument.effective_status == "ACTIVE",
                    )
                )
            ).scalars().all()
        )
        for document in documents:
            document.processing_status = "PENDING"
            document.error_message = None
        await AuditService(self.session).log(
            actor_id=actor_id,
            action="DOC_REINDEX_ALL",
            target_type="document",
            target_id=None,
            detail={"count": len(documents)},
            ip_address=ip_address,
        )
        await self.session.commit()
        for document in documents:
            try:
                await enqueue_process_document(
                    str(document.id), unique_suffix=uuid.uuid4().hex[:8]
                )
            except Exception:
                logger.warning(
                    "投递 ARQ 重索引任务失败 document_id=%s", document.id, exc_info=True
                )
        return len(documents)

    async def delete_document(
        self, document_id: str, *, actor_id: str, ip_address: str | None
    ) -> None:
        document = await self._get_document(document_id)
        storage_path = document.storage_path
        await self.session.delete(document)  # 切片由外键 ON DELETE CASCADE 级联清除
        await AuditService(self.session).log(
            actor_id=actor_id,
            action="DOC_DELETE",
            target_type="document",
            target_id=str(document.id),
            detail={"title": document.title, "file_name": document.file_name},
            ip_address=ip_address,
        )
        await self.session.commit()

        # 磁盘原文件在事务提交后清理，防止回滚后文件丢失
        abs_path = Path(settings.UPLOAD_DIR) / storage_path
        try:
            abs_path.unlink(missing_ok=True)
        except OSError:
            logger.warning(
                "删除磁盘文档失败 document_id=%s path=%s",
                document_id,
                abs_path,
                exc_info=True,
            )