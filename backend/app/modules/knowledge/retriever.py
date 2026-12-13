"""向量检索器（design.md C-KNOWLEDGE-RETRIEVER@1）。

强过滤条件与 ARCHITECTURE.md §6.2 SQL 语义一致：
tenant_id + processing_status='READY' + effective_status='ACTIVE'
+ (expires_at IS NULL OR expires_at > NOW())；
按余弦相似度降序返回，min_score 以下剔除。
调用方先用 LLMGateway.create_embeddings 获取查询向量再传入（避免循环依赖）。

`document_id`（可选）在 SQL `WHERE` 下推，保证限定文档内的切片排序不被其他文档切片挤占；
查询前设置 `hnsw.ef_search`（默认 100，可经 `V11_HNSW_EF_SEARCH` 覆盖）提高 HNSW 召回。
"""

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import KnowledgeChunk, KnowledgeDocument

HNSW_EF_SEARCH = 100


async def apply_hnsw_ef_search(session: AsyncSession) -> int:
    """查询期 HNSW 探测宽度；`SET LOCAL` 需在事务块内生效（AsyncSession 执行即 autobegin）。

    SET 语句不支持绑定参数，ef 已强制为整数，不存在注入面。
    """
    ef = max(int(getattr(settings, "V11_HNSW_EF_SEARCH", HNSW_EF_SEARCH)), 1)
    await session.execute(text(f"SET LOCAL hnsw.ef_search = {ef}"))
    return ef


def _to_document_uuid(document_id: str | uuid.UUID) -> uuid.UUID:
    if isinstance(document_id, uuid.UUID):
        return document_id
    try:
        return uuid.UUID(str(document_id))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"无效的 document_id：{document_id!r}") from exc


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    content: str
    chunk_index: int
    similarity: float
    title: str
    source_url: str | None
    publisher: str | None
    published_at: date | None


class KnowledgeRetriever:
    def __init__(self, session: AsyncSession, tenant_id: str) -> None:
        self.session = session
        self.tenant_id = tenant_id

    async def search(
        self,
        *,
        query_embedding: list[float],
        top_k: int | None = None,
        min_score: float | None = None,
        document_id: str | uuid.UUID | None = None,
    ) -> list[RetrievedChunk]:
        top_k = top_k if top_k is not None else settings.RETRIEVAL_TOP_K
        min_score = min_score if min_score is not None else settings.RETRIEVAL_MIN_SCORE

        document_uuid = None
        if document_id is not None and str(document_id).strip():
            document_uuid = _to_document_uuid(document_id)

        await apply_hnsw_ef_search(self.session)

        conditions = [
            KnowledgeChunk.tenant_id == self.tenant_id,
            KnowledgeDocument.processing_status == "READY",
            KnowledgeDocument.effective_status == "ACTIVE",
            or_(
                KnowledgeDocument.expires_at.is_(None),
                KnowledgeDocument.expires_at > func.now(),
            ),
        ]
        if document_uuid is not None:
            conditions.append(KnowledgeChunk.document_id == document_uuid)

        # 1 - cosine_distance 即余弦相似度；ORDER BY distance ASC 等价相似度降序
        distance = KnowledgeChunk.embedding.cosine_distance(query_embedding)
        stmt = (
            select(
                KnowledgeChunk.id,
                KnowledgeChunk.document_id,
                KnowledgeChunk.content,
                KnowledgeChunk.chunk_index,
                (1 - distance).label("similarity"),
                KnowledgeDocument.title,
                KnowledgeDocument.source_url,
                KnowledgeDocument.publisher,
                KnowledgeDocument.published_at,
            )
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(*conditions)
            .order_by(distance)
            .limit(top_k)
        )
        rows = (await self.session.execute(stmt)).all()

        results: list[RetrievedChunk] = []
        for row in rows:
            similarity = float(row.similarity)
            # 结果已按相似度降序，低于阈值后全部剔除
            if similarity < min_score:
                break
            results.append(
                RetrievedChunk(
                    chunk_id=str(row.id),
                    document_id=str(row.document_id),
                    content=row.content,
                    chunk_index=row.chunk_index,
                    similarity=similarity,
                    title=row.title,
                    source_url=row.source_url,
                    publisher=row.publisher,
                    published_at=row.published_at,
                )
            )
        return results