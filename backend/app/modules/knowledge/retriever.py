"""向量检索器（design.md C-KNOWLEDGE-RETRIEVER@1）。

强过滤条件与 ARCHITECTURE.md §6.2 SQL 语义一致：
tenant_id + processing_status='READY' + effective_status='ACTIVE'
+ (expires_at IS NULL OR expires_at > NOW())；
按余弦相似度降序返回，min_score 以下剔除。
调用方先用 LLMGateway.create_embeddings 获取查询向量再传入（避免循环依赖）。
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import KnowledgeChunk, KnowledgeDocument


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
    ) -> list[RetrievedChunk]:
        top_k = top_k if top_k is not None else settings.RETRIEVAL_TOP_K
        min_score = min_score if min_score is not None else settings.RETRIEVAL_MIN_SCORE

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
            .where(
                KnowledgeChunk.tenant_id == self.tenant_id,
                KnowledgeDocument.processing_status == "READY",
                KnowledgeDocument.effective_status == "ACTIVE",
                or_(
                    KnowledgeDocument.expires_at.is_(None),
                    KnowledgeDocument.expires_at > func.now(),
                ),
            )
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