"""ARQ 异步任务：文档状态流转与向量化（ARCHITECTURE.md §6.1、交互矩阵 #4/#5）。

状态机：PENDING → PROCESSING → READY / FAILED。
切片替换在单事务内完成（先删后插 = 幂等，重复投递安全）。
确定性失败（扫描件/文件缺失/空内容）直接 FAILED；瞬时失败（网络等）
按 ARQ 约定上抛 Retry，指数退避，最多 3 次。
"""

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from arq import Retry
from arq.connections import RedisSettings, create_pool
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import KnowledgeChunk, KnowledgeDocument
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.knowledge.chunker import chunk_document
from app.modules.knowledge.parsers import (
    SCANNED_DOC_MESSAGE,
    DocxArchiveTooLargeError,
    InvalidContentTypeError,
    PdfPageLimitExceededError,
    detect_scanned,
    extract_pages,
)

logger = logging.getLogger("app.knowledge.tasks")

_RETRY_LIMIT = 3
# 格式/体积类异常是确定性失败：重试不会改变结果，直接 FAILED，避免无谓占用 worker。
_NON_RETRYABLE_ERRORS = (
    InvalidContentTypeError,
    DocxArchiveTooLargeError,
    PdfPageLimitExceededError,
)

_arq_pool = None


async def get_arq_pool():
    """API 进程内复用的 ARQ 投递连接池（Worker 进程不使用）。"""
    global _arq_pool
    if _arq_pool is None:
        _arq_pool = await create_pool(RedisSettings.from_dsn(settings.REDIS_URL))
    return _arq_pool


async def enqueue_process_document(
    document_id: str, *, unique_suffix: str | None = None
) -> None:
    """投递文档处理任务。

    job_id 默认按文档 ID 固定（首次上传幂等）；ARQ 对已存在的 job_id 会跳过入队，
    而 keep_result 会保留历史结果，因此「重新索引」必须附加唯一后缀才能真正重投。
    """
    pool = await get_arq_pool()
    job_id = f"knowledge_doc:{document_id}"
    if unique_suffix:
        job_id = f"{job_id}:{unique_suffix}"
    await pool.enqueue_job("process_document", document_id, _job_id=job_id)


async def _mark_failed(document_id: str, message: str) -> None:
    async with SessionLocal() as session:
        document = await session.get(KnowledgeDocument, uuid.UUID(document_id))
        if document is None:
            return
        document.processing_status = "FAILED"
        document.error_message = message[:500]
        await session.commit()
        logger.warning("文档处理失败 document_id=%s reason=%s", document_id, message)


async def process_document(ctx: dict, document_id: str) -> None:
    """ARQ 消费入口：解析 → 扫描件防呆 → 切片 → 分批 embedding → 单事务替换切片。"""
    doc_uuid = uuid.UUID(document_id)
    try:
        async with SessionLocal() as session:
            document = await session.get(KnowledgeDocument, doc_uuid)
            if document is None:
                logger.warning("process_document: 文档不存在 document_id=%s", document_id)
                return
            tenant_id = str(document.tenant_id)
            title = document.title
            publisher = document.publisher
            file_ext = document.file_ext
            storage_path = document.storage_path
            document.processing_status = "PROCESSING"
            document.error_message = None
            await session.commit()

        file_path = Path(settings.UPLOAD_DIR) / storage_path
        if not file_path.is_file():
            await _mark_failed(document_id, "原始文件不存在或已被清理，请重新上传")
            return

        pages = extract_pages(file_path, file_ext)
        if detect_scanned(pages):
            await _mark_failed(document_id, SCANNED_DOC_MESSAGE)
            return

        chunks = chunk_document(title=title, publisher=publisher, pages=pages)
        if not chunks:
            await _mark_failed(document_id, "未从文档中提取到有效文本内容，请检查文件")
            return

        async with SessionLocal() as session:
            embeddings = await LLMGateway(session, tenant_id).create_embeddings(
                [c.content for c in chunks]
            )
            # 单事务幂等替换：清除旧切片 → 批量写入新切片 → 更新文档状态（含 EMBEDDING 记账）
            await session.execute(
                delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc_uuid)
            )
            session.add_all(
                KnowledgeChunk(
                    tenant_id=uuid.UUID(tenant_id),
                    document_id=doc_uuid,
                    chunk_index=c.chunk_index,
                    content=c.content,
                    token_count=c.token_count,
                    page_number=c.page_number,
                    embedding=embedding,
                )
                for c, embedding in zip(chunks, embeddings)
            )
            document = await session.get(KnowledgeDocument, doc_uuid)
            if document is not None:
                document.processing_status = "READY"
                document.chunk_count = len(chunks)
                document.indexed_at = datetime.now(UTC)
            await session.commit()
        logger.info(
            "process_document: 完成 document_id=%s chunks=%d", document_id, len(chunks)
        )
    except _NON_RETRYABLE_ERRORS as exc:
        logger.warning(
            "process_document: 格式/体积校验未通过，直接判定失败 document_id=%s reason=%s",
            document_id,
            exc,
        )
        await _mark_failed(document_id, str(exc) or "文件格式校验未通过，已判定处理失败")
    except Exception:
        job_try = int(ctx.get("job_try", 1))
        if job_try >= _RETRY_LIMIT:
            logger.exception("process_document: 重试耗尽 document_id=%s", document_id)
            await _mark_failed(
                document_id, "异步处理失败（已自动重试），请稍后在管理端重新索引"
            )
        else:
            logger.warning(
                "process_document: 第 %d 次失败，将指数退避重试 document_id=%s",
                job_try,
                document_id,
                exc_info=True,
            )
            raise Retry(defer=2**job_try) from None