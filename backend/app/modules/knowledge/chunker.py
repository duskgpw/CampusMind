"""中文语义切片（ARCHITECTURE.md §6.1 第 3 步）。

目标块 600 字符、相邻块重叠 100 字符；在句读/标题边界断开避免截断条款；
每个切片头部注入文档上下文前缀，提升跨段条款检索准确度。
"""

import re
from dataclasses import dataclass

from app.modules.knowledge.parsers import PageContent

CHUNK_SIZE = 600
CHUNK_OVERLAP = 100

# 标题/句读边界字符（含换行，可命中 Markdown 标题行与空行边界）
_BOUNDARY_CHARS = "。\n！？；;!?."


@dataclass
class DocumentChunk:
    chunk_index: int
    content: str  # 含上下文前缀，作为 embedding 与检索正文
    page_number: int | None
    token_count: int


def build_context_prefix(title: str, publisher: str | None) -> str:
    if publisher:
        return f"【文档：{title} | 发布单位：{publisher}】"
    return f"【文档：{title}】"


def estimate_tokens(text: str) -> int:
    """轻量估算：非 ASCII（中文）按 1 token/字，ASCII 按 1 token/4 字符。"""
    ascii_count = sum(1 for ch in text if ord(ch) < 128)
    non_ascii_count = len(text) - ascii_count
    return max(1, ascii_count // 4 + non_ascii_count)


def _last_boundary(text: str, start: int, end: int) -> int | None:
    """在 (start, end) 内从后往前找最近的边界断点（返回断点后位置）。"""
    for i in range(end - 1, start, -1):
        if text[i] in _BOUNDARY_CHARS:
            return i + 1
    return None


def split_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]
    chunks: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            boundary = _last_boundary(text, start, end)
            # 边界过近时退回硬截断，避免产生过短碎块
            if boundary is not None and boundary > start + chunk_size // 2:
                end = boundary
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= length:
            break
        # 重叠回退；保证每次至少前进 1 字符防死循环
        start = max(end - overlap, start + 1)
    return chunks


def chunk_document(
    *,
    title: str,
    publisher: str | None,
    pages: list[PageContent],
    chunk_size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
) -> list[DocumentChunk]:
    """按页切片（页码精确溯源），chunk_index 全文档连续递增。"""
    prefix = build_context_prefix(title, publisher)
    chunks: list[DocumentChunk] = []
    index = 0
    for page in pages:
        for piece in split_text(page.text, chunk_size, overlap):
            content = f"{prefix}{piece}"
            chunks.append(
                DocumentChunk(
                    chunk_index=index,
                    content=content,
                    page_number=page.page_number,
                    token_count=estimate_tokens(content),
                )
            )
            index += 1
    return chunks