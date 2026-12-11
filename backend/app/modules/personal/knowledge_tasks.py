"""个人私有文档 ARQ 任务（design.md C-PERSONAL-KB@1，G-19 重复投递幂等）。

process_personal_document 流程：SETNX(job_key) 抢占 → 解析/扫描件防呆 → 切片
→ 分批 embedding → 单事务先删后插切片 → READY。
确定性失败（文件缺失/扫描件/空内容）直接 failed；瞬时失败按 ARQ 约定 Retry 指数退避。

job_key = sha256(document_id + file_hash_sha256 + pipeline_version)，Redis SETNX 保证
同一文档同版本并发重复投递仅一次生效；处理结束释放键，使 reindex 可以重跑。
幂等的最终兜底是 `uq_personal_chunks_doc_idx(document_id, chunk_index)`。
"""

import hashlib
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from arq import Retry
from sqlalchemy import delete

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.redis import get_redis
from app.models import PersonalDocument, PersonalKnowledgeChunk
from app.modules.ai_gateway.gateway import LLMGateway
from app.modules.knowledge.chunker import chunk_document
from app.modules.knowledge.parsers import (
    SCANNED_DOC_MESSAGE,
    detect_scanned,
    extract_pages,
)
from app.modules.knowledge.tasks import get_arq_pool

logger = logging.getLogger("app.personal.knowledge_tasks")

PIPELINE_VERSION = "v1.1-personal-1"
_RETRY_LIMIT = 3
_JOB_KEY_TTL_SECONDS = 900


def _job_key(document_id: str, file_hash: str) -> str:
    digest = hashlib.sha256(
        f"{document_id}{file_hash}{PIPELINE_VERSION}".encode()
    ).hexdigest()
    return f"personal_doc_job:{digest}"


async def enqueue_process_personal_document(
    document_id: str, *, unique_suffix: str | None = None
) -> None:
    """投递个人文档处理任务；job_id 固定按文档 ID，重索引需附加唯一后缀。"""
    pool = await get_arq_pool()
    job_id = f"personal_doc:{document_id}"
    if unique_suffix:
        job_id = f"{job_id}:{unique_suffix}"
    await pool.enqueue_job("process_personal_document", document_id, _job_id=job_id)


async def _mark_failed(document_id: str, message: str) -> None:
    async with SessionLocal() as session:
        document = await session.get(PersonalDocument, uuid.UUID(document_id))
        if document is None or document.deleted_at is not None:
            return
        document.processing_status = "failed"
        document.error_message = message[:500]
        await session.commit()
        logger.warning("个人文档处理失败 document_id=%s reason=%s", document_id, message)


async def process_personal_document(ctx: dict, document_id: str) -> None:
    doc_uuid = uuid.UUID(document_id)
    redis = get_redis()
    job_key: str | None = None
    acquired = False
    try:
        async with SessionLocal() as session:
            document = await session.get(PersonalDocument, doc_uuid)
            if document is None or document.deleted_at is not None:
                logger.info(
                    "process_personal_document: 文档不存在或已删除 document_id=%s",
                    document_id,
                )
                return
            job_key = _job_key(document_id, document.file_hash_sha256)
            acquired = bool(
                await redis.set(job_key, "1", nx=True, ex=_JOB_KEY_TTL_SECONDS)
            )
            if not acquired:
                logger.info(
                    "process_personal_document: 已存在并发执行，跳过 document_id=%s",
                    document_id,
                )
                return

            # commit 会过期 ORM 属性，所需字段必须在 commit 之前取出
            tenant_id = str(document.tenant_id)
            owner_id = document.owner_id
            title = document.document_name
            file_ext = document.file_ext
            storage_path = document.storage_path
            document.processing_status = "processing"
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

        chunks = chunk_document(title=title, publisher=None, pages=pages)
        if not chunks:
            await _mark_failed(document_id, "未从文档中提取到有效文本内容，请检查文件")
            return

        async with SessionLocal() as session:
            embeddings = await LLMGateway(session, tenant_id).create_embeddings(
                [c.content for c in chunks]
            )
            # 单事务幂等替换：清除旧切片 → 批量写入新切片 → 更新文档状态
            await session.execute(
                delete(PersonalKnowledgeChunk).where(
                    PersonalKnowledgeChunk.document_id == doc_uuid
                )
            )
            session.add_all(
                PersonalKnowledgeChunk(
                    tenant_id=uuid.UUID(tenant_id),
                    owner_id=owner_id,
                    document_id=doc_uuid,
                    chunk_index=c.chunk_index,
                    content=c.content,
                    token_count=c.token_count,
                    page_number=c.page_number,
                    embedding=embedding,
                )
                for c, embedding in zip(chunks, embeddings)
            )
            document = await session.get(PersonalDocument, doc_uuid)
            if document is None or document.deleted_at is not None:
                await session.rollback()
                logger.info(
                    "process_personal_document: 处理期间文档被删除，丢弃结果 document_id=%s",
                    document_id,
                )
                return
            document.processing_status = "ready"
            document.chunk_count = len(chunks)
            document.indexed_at = datetime.now(UTC)
            document.error_message = None
            await session.commit()
        logger.info(
            "process_personal_document: 完成 document_id=%s chunks=%d",
            document_id,
            len(chunks),
        )
    except Exception:
        job_try = int(ctx.get("job_try", 1))
        if job_try >= _RETRY_LIMIT:
            logger.exception(
                "process_personal_document: 重试耗尽 document_id=%s", document_id
            )
            await _mark_failed(
                document_id, "异步处理失败（已自动重试），请稍后重新索引"
            )
        else:
            logger.warning(
                "process_personal_document: 第 %d 次失败，将指数退避重试 document_id=%s",
                job_try,
                document_id,
                exc_info=True,
            )
            raise Retry(defer=2**job_try) from None
    finally:
        if acquired and job_key:
            try:
                await redis.delete(job_key)
            except Exception:
                logger.warning(
                    "process_personal_document: 释放 job_key 失败 document_id=%s",
                    document_id,
                    exc_info=True,
                )