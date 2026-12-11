"""V1.1 个人私有知识库（T7 / C-PERSONAL-KB@1）。

- REQ-KB-01：50 份 / 200MB 边界预检 429，且 0 落库（先预检后读流）。
- REQ-KB-02：检索强制 owner_id + tenant_id，跨用户 0 结果 / 404。
- REQ-KB-04：同 owner 同 file_hash 重复上传 409 DUPLICATE_SUBMISSION。
- G-08 常量与去重键稳定性（联合检索归并口径）。
"""

import hashlib
import uuid

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models import PersonalDocument, PersonalKnowledgeChunk, User
from app.modules.personal import retriever as retriever_module
from app.modules.personal.knowledge_service import (
    PERSONAL_MAX_DOC_COUNT,
    PERSONAL_MAX_TOTAL_BYTES,
)
from app.modules.personal.retriever import PersonalRetriever
from tests.conftest import insert_user, login_headers, register_user

pytestmark = pytest.mark.anyio


async def _student(client, db_session, email: str) -> tuple[User, dict]:
    await register_user(client, email)
    headers = await login_headers(client, email)
    user = (await db_session.execute(select(User).where(User.email == email))).scalar_one()
    return user, headers


async def _upload(client, headers, *, filename: str = "a.txt", content: bytes = b"hello"):
    return await client.post(
        "/api/v1/personal/knowledge/documents",
        data={"title": "个人文档"},
        files={"file": (filename, content, "text/plain")},
        headers=headers,
    )


async def _seed_documents(session, user, *, count: int, size_bytes: int = 1) -> None:
    for index in range(count):
        session.add(
            PersonalDocument(
                tenant_id=user.tenant_id,
                owner_id=user.id,
                document_name=f"seed-{index}",
                file_name=f"seed-{index}.txt",
                file_ext="txt",
                file_size_bytes=size_bytes,
                file_hash_sha256=f"{index:064d}",
                storage_path=f"personal/{user.id}/seed-{index}.txt",
                processing_status="ready",
            )
        )
    await session.commit()


async def _owner_document_count(session, user) -> int:
    return int(
        (
            await session.execute(
                select(func.count(PersonalDocument.id)).where(
                    PersonalDocument.owner_id == user.id,
                    PersonalDocument.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    )


async def test_upload_list_detail_and_soft_delete(client, db_session):
    user, headers = await _student(client, db_session, "v11-kb@test.edu")

    uploaded = await _upload(client, headers, content=b"student card guide")
    assert uploaded.status_code == 200, uploaded.text
    document = uploaded.json()["data"]

    assert document["processing_status"] == "pending"

    listed = await client.get(
        "/api/v1/personal/knowledge/documents", headers=headers
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["total"] == 1

    detail = await client.get(
        f"/api/v1/personal/knowledge/documents/{document['id']}", headers=headers
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["id"] == document["id"]

    deleted = await client.delete(
        f"/api/v1/personal/knowledge/documents/{document['id']}", headers=headers
    )
    assert deleted.status_code == 200, deleted.text
    assert (
        await client.get(
            f"/api/v1/personal/knowledge/documents/{document['id']}", headers=headers
        )
    ).status_code == 404
    assert await _owner_document_count(db_session, user) == 0


async def test_quota_doc_count_boundary_429_without_insert(client, db_session):
    user, headers = await _student(client, db_session, "v11-kb-count@test.edu")
    await _seed_documents(db_session, user, count=PERSONAL_MAX_DOC_COUNT - 1)

    # 49 份：未达上限，可上传成功
    ok = await _upload(client, headers, content=b"49th")
    assert ok.status_code == 200, ok.text
    assert await _owner_document_count(db_session, user) == PERSONAL_MAX_DOC_COUNT

    # 50 份：命中上限，429 且不落库
    blocked = await _upload(client, headers, content=b"51st")
    assert blocked.status_code == 429, blocked.text
    assert blocked.json()["code"] == "QUOTA_EXCEEDED"
    assert await _owner_document_count(db_session, user) == PERSONAL_MAX_DOC_COUNT


async def test_quota_total_bytes_boundary_429_without_insert(client, db_session):
    user, headers = await _student(client, db_session, "v11-kb-bytes@test.edu")
    await _seed_documents(db_session, user, count=1, size_bytes=PERSONAL_MAX_TOTAL_BYTES)

    blocked = await _upload(client, headers, content=b"one more byte")
    assert blocked.status_code == 429, blocked.text
    assert blocked.json()["code"] == "QUOTA_EXCEEDED"
    assert await _owner_document_count(db_session, user) == 1


async def test_duplicate_file_hash_returns_409(client, db_session):
    user, headers = await _student(client, db_session, "v11-kb-dup@test.edu")
    payload = b"same content for dedup"

    first = await _upload(client, headers, content=payload)
    assert first.status_code == 200, first.text
    expected_hash = hashlib.sha256(payload).hexdigest()

    second = await _upload(client, headers, content=payload)
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "DUPLICATE_SUBMISSION"

    stored = (
        await db_session.execute(
            select(PersonalDocument).where(PersonalDocument.owner_id == user.id)
        )
    ).scalars().all()
    assert len(stored) == 1
    assert stored[0].file_hash_sha256 == expected_hash


async def test_personal_retriever_is_owner_isolated(db_session):

    owner = await insert_user(
        db_session, email=f"v11-kb-owner-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )
    other = await insert_user(
        db_session, email=f"v11-kb-other-{uuid.uuid4().hex[:8]}@test.edu", role="STUDENT"
    )
    tenant_id = owner.tenant_id

    document = PersonalDocument(
        tenant_id=tenant_id,
        owner_id=owner.id,
        document_name="owner-doc",
        file_name="owner.txt",
        file_ext="txt",
        file_size_bytes=5,
        file_hash_sha256="f" * 64,
        storage_path=f"personal/{owner.id}/owner.txt",
        processing_status="ready",
    )
    db_session.add(document)
    await db_session.flush()
    embedding = [1.0] + [0.0] * (settings.EMBEDDING_DIM - 1)
    db_session.add(
        PersonalKnowledgeChunk(
            tenant_id=tenant_id,
            owner_id=owner.id,
            document_id=document.id,
            chunk_index=0,
            content="学生证补办材料",
            token_count=6,
            embedding=embedding,
        )
    )
    await db_session.commit()

    query = [1.0] + [0.0] * (settings.EMBEDDING_DIM - 1)
    own_results = await PersonalRetriever(db_session, tenant_id).search(
        owner_id=owner.id, query_embedding=query
    )
    assert len(own_results) == 1
    assert own_results[0].document_id == str(document.id)

    other_results = await PersonalRetriever(db_session, tenant_id).search(
        owner_id=other.id, query_embedding=query
    )
    assert other_results == []


def test_g08_retrieval_constants_and_dedup_key():
    assert retriever_module.PUBLIC_TOP_K == 5
    assert retriever_module.PUBLIC_MIN_SCORE == 0.45
    assert retriever_module.PUBLIC_STRONG_SCORE == 0.58
    assert retriever_module.PERSONAL_TOP_K == 5
    assert retriever_module.PERSONAL_MIN_SCORE == 0.40
    assert retriever_module.UNIFIED_MAX_RESULTS == 8
    assert retriever_module.HNSW_EF_SEARCH == 100
    assert retriever_module._dedup_key("doc", 1) == retriever_module._dedup_key("doc", 1)
    assert retriever_module._dedup_key("doc", 1) != retriever_module._dedup_key("doc", 2)