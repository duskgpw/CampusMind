"""个人私有检索与公共+个人联合检索（design.md C-PERSONAL-KB@1、V1.1 裁决 G-08）。

PersonalRetriever.search 强制 `tenant_id` + `owner_id` 双过滤（`owner_id` 冗余在切片列上，
用于 HNSW 预过滤），只检索未软删且 ready 的个人文档。

UnifiedKnowledgeRetriever 按 G-08：
- 公共域 top_k=5、阈值 0.45（强命中 0.58 沿用，作为结果标记，不改变归并顺序）；
- 个人域 top_k=5、阈值 0.40；
- 按 cosine 相似度降序归并、`sha256(document_id+chunk_index)` 去重、总上限 8；
- 查询期 `SET LOCAL hnsw.ef_search = 100`（可经 `V11_HNSW_EF_SEARCH` 覆盖）；
- 结果标注 `scope: PUBLIC | PERSONAL`。

同一 AsyncSession 不允许并发操作，两域顺序检索；单域异常降级为空列表并置 `partial=True`。
查询向量由调用方经 `LLMGateway.create_embeddings` 生成后传入（避免循环依赖）。
"""

import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import PersonalDocument, PersonalKnowledgeChunk
from app.modules.knowledge.retriever import KnowledgeRetriever, RetrievedChunk

logger = logging.getLogger("app.personal.retriever")

PUBLIC_TOP_K = 5
PUBLIC_MIN_SCORE = 0.45
PUBLIC_STRONG_SCORE = 0.58
PERSONAL_TOP_K = 5
PERSONAL_MIN_SCORE = 0.40
UNIFIED_MAX_RESULTS = 8
HNSW_EF_SEARCH = 100

_PERSONAL_READY_STATUS = "ready"


async def apply_hnsw_ef_search(session: AsyncSession) -> int:
    """查询期 HNSW 探测宽度；SET LOCAL 需在事务块内生效（AsyncSession 执行即 autobegin）。

    SET 语句不支持绑定参数，ef 已强制为整数，不存在注入面。
    """
    ef = max(int(getattr(settings, "V11_HNSW_EF_SEARCH", HNSW_EF_SEARCH)), 1)
    await session.execute(text(f"SET LOCAL hnsw.ef_search = {ef}"))
    return ef


@dataclass
class PersonalRetrievedChunk:
    chunk_id: str
    document_id: str
    content: str
    chunk_index: int
    similarity: float
    document_name: str
    file_name: str
    page_number: int | None


@dataclass
class UnifiedChunk:
    chunk_id: str
    document_id: str
    content: str
    chunk_index: int
    similarity: float
    scope: str  # PUBLIC | PERSONAL
    title: str
    source_url: str | None = None
    publisher: str | None = None
    published_at: date | None = None
    page_number: int | None = None
    # 公共域强命中标记（sim >= 0.58）；个人域按 G-08 无强门，恒为 False
    is_strong: bool = False


@dataclass
class UnifiedSearchResult:
    chunks: list[UnifiedChunk]
    partial: bool = False  # 任一域异常降级时为 True


class PersonalRetriever:
    def __init__(self, session: AsyncSession, tenant_id: str | uuid.UUID) -> None:
        self.session = session
        self.tenant_id = uuid.UUID(str(tenant_id))

    async def search(
        self,
        *,
        owner_id: str | uuid.UUID,
        query_embedding: list[float],
        top_k: int = PERSONAL_TOP_K,
        min_score: float = PERSONAL_MIN_SCORE,
    ) -> list[PersonalRetrievedChunk]:
        await apply_hnsw_ef_search(self.session)
        owner_pk = uuid.UUID(str(owner_id))

        # 1 - cosine_distance 即余弦相似度；ORDER BY distance ASC 等价相似度降序
        distance = PersonalKnowledgeChunk.embedding.cosine_distance(query_embedding)
        stmt = (
            select(
                PersonalKnowledgeChunk.id,
                PersonalKnowledgeChunk.document_id,
                PersonalKnowledgeChunk.content,
                PersonalKnowledgeChunk.chunk_index,
                PersonalKnowledgeChunk.page_number,
                (1 - distance).label("similarity"),
                PersonalDocument.document_name,
                PersonalDocument.file_name,
            )
            .join(
                PersonalDocument,
                PersonalDocument.id == PersonalKnowledgeChunk.document_id,
            )
            .where(
                PersonalKnowledgeChunk.tenant_id == self.tenant_id,
                PersonalKnowledgeChunk.owner_id == owner_pk,
                PersonalDocument.deleted_at.is_(None),
                PersonalDocument.processing_status == _PERSONAL_READY_STATUS,
            )
            .order_by(distance)
            .limit(top_k)
        )
        rows = (await self.session.execute(stmt)).all()

        results: list[PersonalRetrievedChunk] = []
        for row in rows:
            similarity = float(row.similarity)
            if similarity < min_score:
                break
            results.append(
                PersonalRetrievedChunk(
                    chunk_id=str(row.id),
                    document_id=str(row.document_id),
                    content=row.content,
                    chunk_index=row.chunk_index,
                    similarity=similarity,
                    document_name=row.document_name,
                    file_name=row.file_name,
                    page_number=row.page_number,
                )
            )
        return results


class UnifiedKnowledgeRetriever:
    def __init__(self, session: AsyncSession, tenant_id: str | uuid.UUID) -> None:
        self.session = session
        self.tenant_id = uuid.UUID(str(tenant_id))

    async def search(
        self,
        *,
        owner_id: str | uuid.UUID,
        query_embedding: list[float],
        public_top_k: int = PUBLIC_TOP_K,
        public_min_score: float = PUBLIC_MIN_SCORE,
        personal_top_k: int = PERSONAL_TOP_K,
        personal_min_score: float = PERSONAL_MIN_SCORE,
        max_results: int = UNIFIED_MAX_RESULTS,
    ) -> UnifiedSearchResult:
        partial = False

        # 公共与个人共用同一 Session，必须先设置 ef_search；两域顺序执行（Session 不支持并发）
        await apply_hnsw_ef_search(self.session)

        public_chunks: list[RetrievedChunk] = []
        try:
            public_chunks = await KnowledgeRetriever(
                self.session, str(self.tenant_id)
            ).search(
                query_embedding=query_embedding,
                top_k=public_top_k,
                min_score=public_min_score,
            )
        except Exception:
            logger.warning("公共知识检索失败，联合检索降级", exc_info=True)
            partial = True

        personal_chunks: list[PersonalRetrievedChunk] = []
        try:
            personal_chunks = await PersonalRetriever(
                self.session, self.tenant_id
            ).search(
                owner_id=owner_id,
                query_embedding=query_embedding,
                top_k=personal_top_k,
                min_score=personal_min_score,
            )
        except Exception:
            logger.warning("个人知识检索失败，联合检索降级", exc_info=True)
            partial = True

        merged: list[UnifiedChunk] = [
            UnifiedChunk(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                content=chunk.content,
                chunk_index=chunk.chunk_index,
                similarity=chunk.similarity,
                scope="PUBLIC",
                title=chunk.title,
                source_url=chunk.source_url,
                publisher=chunk.publisher,
                published_at=chunk.published_at,
                is_strong=chunk.similarity >= PUBLIC_STRONG_SCORE,
            )
            for chunk in public_chunks
        ]
        merged.extend(
            UnifiedChunk(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                content=chunk.content,
                chunk_index=chunk.chunk_index,
                similarity=chunk.similarity,
                scope="PERSONAL",
                title=chunk.document_name,
                page_number=chunk.page_number,
            )
            for chunk in personal_chunks
        )
        merged.sort(key=lambda chunk: chunk.similarity, reverse=True)

        deduped: list[UnifiedChunk] = []
        seen: set[str] = set()
        for chunk in merged:
            key = _dedup_key(chunk.document_id, chunk.chunk_index)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(chunk)
            if len(deduped) >= max_results:
                break
        return UnifiedSearchResult(chunks=deduped, partial=partial)



def _dedup_key(document_id: str, chunk_index: int) -> str:
    return hashlib.sha256(f"{document_id}{chunk_index}".encode()).hexdigest()