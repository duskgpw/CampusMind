"""知识库管线测试（R11）：全格式解析 READY、扫描件防呆、双重状态过滤、删除级联清盘。"""

import os
import uuid as uuid_lib
from datetime import datetime
from io import BytesIO

import fitz
import pytest
from docx import Document as DocxDocument
from sqlalchemy import select

from app.common.exceptions import FileTooLargeError
from app.core.config import settings
from app.models import KnowledgeChunk, KnowledgeDocument, Tenant
from app.modules.knowledge import parsers
from app.modules.knowledge.parsers import DocxArchiveTooLargeError
from app.modules.knowledge.retriever import KnowledgeRetriever
from app.modules.knowledge.service import read_upload_limited
from app.modules.knowledge.tasks import _RETRY_LIMIT, process_document
from tests.conftest import (
    TEST_TENANT_CODE,
    admin_headers,
    upload_knowledge_document,
)

pytestmark = pytest.mark.anyio

SAMPLE_TEXT = (
    "学生证补办流程：本人持身份证到学生处办理，填写补办申请表。"
    "补办学生证一般需要 3 个工作日，工本费 10 元，遗失声明需在校园网公示。"
) * 3


def _pdf_bytes(pages: list[str]) -> bytes:
    doc = fitz.open()
    for text_value in pages:
        page = doc.new_page()
        if text_value:
            page.insert_text((72, 72), text_value, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def _docx_bytes(paragraphs: list[str]) -> bytes:
    document = DocxDocument()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    buf = BytesIO()
    document.save(buf)
    return buf.getvalue()


async def _load_document(db_session, document_id: str) -> KnowledgeDocument:
    return (
        await db_session.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.id == uuid_lib.UUID(document_id)
            )
        )
    ).scalar_one()


async def _process_to_completion(db_session, document: dict) -> KnowledgeDocument:
    await process_document({"job_try": 1}, str(document["id"]))
    return await _load_document(db_session, document["id"])


async def test_txt_pipeline_reaches_ready(client, db_session, mock_llm):
    _, admin_h = await admin_headers(db_session)
    doc = await upload_knowledge_document(
        client, admin_h, filename="guide.txt", content=SAMPLE_TEXT.encode("utf-8")
    )
    assert doc["processing_status"] == "PENDING"

    refreshed = await _process_to_completion(db_session, doc)
    assert refreshed.processing_status == "READY"
    assert refreshed.chunk_count > 0
    assert refreshed.indexed_at is not None

    chunks = (
        await db_session.execute(
            select(KnowledgeChunk).where(KnowledgeChunk.document_id == refreshed.id)
        )
    ).scalars().all()
    assert len(chunks) == refreshed.chunk_count


async def test_all_supported_formats_reach_ready(client, db_session, mock_llm):
    _, admin_h = await admin_headers(db_session)
    cases = [
        ("a.txt", SAMPLE_TEXT.encode("utf-8")),
        ("b.md", ("# 学生证补办指南\n\n" + SAMPLE_TEXT).encode("utf-8")),
        (
            "c.docx",
            _docx_bytes([SAMPLE_TEXT[:200], "表格：学籍证明办理地点为教务处一楼。"]),
        ),
        (
            "d.pdf",
            _pdf_bytes(
                [
                    "Renew student card: bring your ID card to the office.",
                    "Fill the application form. Fee is 10 yuan, 3 working days.",
                ]
            ),
        ),
    ]
    for filename, content in cases:
        doc = await upload_knowledge_document(
            client, admin_h, filename=filename, content=content
        )
        refreshed = await _process_to_completion(db_session, doc)
        assert refreshed.processing_status == "READY", (
            f"{filename} 处理失败：{refreshed.error_message}"
        )
        assert refreshed.chunk_count > 0


async def test_scanned_pdf_marked_failed(client, db_session, mock_llm):
    _, admin_h = await admin_headers(db_session)
    doc = await upload_knowledge_document(
        client, admin_h, filename="scan.pdf", content=_pdf_bytes(["", "", ""])
    )
    refreshed = await _process_to_completion(db_session, doc)
    assert refreshed.processing_status == "FAILED"
    assert "扫描件" in (refreshed.error_message or "")


async def test_expired_document_blocked_from_retrieval(client, db_session, mock_llm):
    _, admin_h = await admin_headers(db_session)
    doc = await upload_knowledge_document(
        client, admin_h, filename="expire.txt", content=SAMPLE_TEXT.encode("utf-8")
    )
    await _process_to_completion(db_session, doc)

    tenant = (
        await db_session.execute(select(Tenant).where(Tenant.code == TEST_TENANT_CODE))
    ).scalar_one()
    retriever = KnowledgeRetriever(db_session, str(tenant.id))
    query_vec = mock_llm["vector_for"]("学生证补办材料")
    hits = await retriever.search(query_embedding=query_vec)
    assert len(hits) >= 1

    # 业务有效状态改为 EXPIRED 后，双重过滤立即屏蔽（无需重跑向量）
    resp = await client.patch(
        f"/api/v1/admin/knowledge/documents/{doc['id']}",
        json={"effective_status": "EXPIRED"},
        headers=admin_h,
    )
    assert resp.status_code == 200
    db_session.expire_all()
    hits_after = await retriever.search(query_embedding=query_vec)
    assert hits_after == []


async def test_patch_document_returns_serializable_updated_at(
    client, db_session, mock_llm
):
    """回归：PATCH 文档须返回 200 且 updated_at 可序列化（修复 MissingGreenlet/ResponseValidationError）。"""
    _, admin_h = await admin_headers(db_session)
    doc = await upload_knowledge_document(
        client, admin_h, filename="patch.txt", content=SAMPLE_TEXT.encode("utf-8")
    )
    await _process_to_completion(db_session, doc)

    resp = await client.patch(
        f"/api/v1/admin/knowledge/documents/{doc['id']}",
        json={"title": "更新后的文档标题"},
        headers=admin_h,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["title"] == "更新后的文档标题"
    assert data["updated_at"]
    # 必须是合法 ISO-8601 时间戳（能解析即证明字段已正常序列化）
    datetime.fromisoformat(data["updated_at"].replace("Z", "+00:00"))


async def test_delete_document_cascades_chunks_and_disk_file(
    client, db_session, mock_llm
):
    _, admin_h = await admin_headers(db_session)
    doc = await upload_knowledge_document(
        client, admin_h, filename="delete.txt", content=SAMPLE_TEXT.encode("utf-8")
    )
    refreshed = await _process_to_completion(db_session, doc)
    assert refreshed.processing_status == "READY"
    disk_path = os.path.join(settings.UPLOAD_DIR, refreshed.storage_path)
    assert os.path.exists(disk_path)

    resp = await client.delete(
        f"/api/v1/admin/knowledge/documents/{doc['id']}", headers=admin_h
    )
    assert resp.status_code == 200

    db_session.expire_all()
    remaining = (
        await db_session.execute(
            select(KnowledgeChunk).where(
                KnowledgeChunk.document_id == uuid_lib.UUID(doc["id"])
            )
        )
    ).scalars().all()
    assert remaining == []
    assert not os.path.exists(disk_path)

class _FakeUpload:
    """模拟 file.size=None 的上传流，用于验证分块硬上限不依赖前置 size。"""

    def __init__(self, data: bytes) -> None:
        self._buffer = BytesIO(data)
        self.size = None

    async def read(self, size: int = -1) -> bytes:
        return self._buffer.read(size)


async def test_read_upload_limited_enforces_cap_when_size_none():
    """S-M2/S-M7：file.size=None 时仍按累计字节硬中断，超限抛 413。"""
    payload = b"a" * (1024 * 1024 + 1)
    with pytest.raises(FileTooLargeError):
        await read_upload_limited(_FakeUpload(payload), max_bytes=1024 * 1024)

    ok = await read_upload_limited(_FakeUpload(b"hello"), max_bytes=1024 * 1024)
    assert ok == b"hello"


async def test_admin_upload_over_limit_returns_413(
    client, db_session, mock_llm, monkeypatch
):
    """S-M2：分块读取累计超过 MAX_UPLOAD_MB 时返回 413 FILE_TOO_LARGE。"""
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 1)
    _, admin_h = await admin_headers(db_session)
    resp = await client.post(
        "/api/v1/admin/knowledge/documents",
        data={"title": "超限文档", "effective_status": "ACTIVE"},
        files={"file": ("big.txt", b"a" * (1024 * 1024 + 1), "text/plain")},
        headers=admin_h,
    )
    assert resp.status_code == 413, resp.text
    assert resp.json()["code"] == "FILE_TOO_LARGE"


async def test_upload_rejects_fake_extension_by_magic_bytes(client, db_session, mock_llm):
    """S-M11：扩展名与内容不符（PDF 内容伪装成 .docx）应 400 拒绝且错误信息明确。"""
    _, admin_h = await admin_headers(db_session)
    resp = await client.post(
        "/api/v1/admin/knowledge/documents",
        data={"title": "伪造类型", "effective_status": "ACTIVE"},
        files={"file": ("fake.docx", b"%PDF-1.7 fake body", "application/octet-stream")},
        headers=admin_h,
    )
    assert resp.status_code == 400, resp.text
    body = resp.json()
    assert body["code"] == "BAD_REQUEST"
    assert "不符" in body["message"]


async def test_oversized_docx_raises_before_decompress(tmp_path, monkeypatch):
    """S-M12：解压总量超限时在解压前抛错，避免 ZIP 炸弹 OOM。"""
    monkeypatch.setattr(parsers, "_MAX_DOCX_UNCOMPRESSED_BYTES", 2048)
    path = tmp_path / "bomb.docx"
    path.write_bytes(_docx_bytes(["x" * 5000]))
    with pytest.raises(DocxArchiveTooLargeError):
        parsers.extract_pages(path, "docx")


async def test_oversized_docx_marks_failed_not_oom(client, db_session, mock_llm, monkeypatch):
    """S-M12：超大 DOCX 最终判定 FAILED（重试耗尽）而非 OOM 崩溃。"""
    monkeypatch.setattr(parsers, "_MAX_DOCX_UNCOMPRESSED_BYTES", 2048)
    _, admin_h = await admin_headers(db_session)
    doc = await upload_knowledge_document(
        client, admin_h, filename="bomb.docx", content=_docx_bytes(["y" * 5000])
    )
    await process_document({"job_try": _RETRY_LIMIT}, str(doc["id"]))
    refreshed = await _load_document(db_session, doc["id"])
    assert refreshed.processing_status == "FAILED"