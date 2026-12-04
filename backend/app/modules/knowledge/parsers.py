"""文档解析与扫描件防呆（ARCHITECTURE.md §6.1 第 2 步）。

- PDF：PyMuPDF 按页提取并保留页码；
- DOCX：python-docx 段落与表格；
- TXT/MD：UTF-8 优先，GB18030 兼容回退；
- 扫描件判定：平均每页有效字符（去空白）< 20。
"""

import re
from dataclasses import dataclass
from pathlib import Path

import fitz  # PyMuPDF
from docx import Document as DocxDocument

SCANNED_DOC_MESSAGE = "文件内容疑似纯图片扫描件，无法提取有效文字，请上传文字版文档"
_SCANNED_MIN_CHARS_PER_PAGE = 20

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INLINE_BLANK_RE = re.compile(r"[ \t]+")


@dataclass
class PageContent:
    page_number: int | None  # 仅 PDF 有原始页码，其余为 None
    text: str


class ScannedDocumentError(Exception):
    """纯图片扫描件，无法提取有效文字。"""


def clean_text(raw: str) -> str:
    """去控制字符、合并行内空白；保留换行结构（Markdown 标题与段落边界切分依赖）。"""
    raw = _CONTROL_RE.sub("", raw)
    lines = [_INLINE_BLANK_RE.sub(" ", line).strip() for line in raw.splitlines()]
    cleaned: list[str] = []
    blank_run = 0
    for line in lines:
        if line:
            cleaned.append(line)
            blank_run = 0
        else:
            blank_run += 1
            if blank_run == 1:
                cleaned.append("")
    return "\n".join(cleaned).strip()


def _extract_pdf(path: Path) -> list[PageContent]:
    pages: list[PageContent] = []
    with fitz.open(str(path)) as doc:
        for page_no, page in enumerate(doc, start=1):
            pages.append(PageContent(page_number=page_no, text=page.get_text("text")))
    return pages


def _extract_docx(path: Path) -> str:
    document = DocxDocument(str(path))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def read_text_file(path: Path) -> str:
    """UTF-8 优先读取，兼容 GB18030（部分校内旧文档）。"""
    data = path.read_bytes()
    for encoding in ("utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("gb18030", errors="replace")


def extract_pages(path: Path, file_ext: str) -> list[PageContent]:
    """按扩展名分派解析并做统一清洗。不支持类型抛 ValueError。"""
    ext = file_ext.lower()
    if ext == "pdf":
        pages = _extract_pdf(path)
    elif ext == "docx":
        pages = [PageContent(page_number=None, text=_extract_docx(path))]
    elif ext in ("txt", "md"):
        pages = [PageContent(page_number=None, text=read_text_file(path))]
    else:
        raise ValueError(f"不支持的文件类型: {ext}")
    return [
        PageContent(page_number=p.page_number, text=clean_text(p.text)) for p in pages
    ]


def _effective_chars(text: str) -> int:
    return len(re.sub(r"\s", "", text))


def detect_scanned(pages: list[PageContent]) -> bool:
    """平均每页有效字符 < 20 判定为纯图片扫描件。"""
    if not pages:
        return True
    total = sum(_effective_chars(p.text) for p in pages)
    return total / len(pages) < _SCANNED_MIN_CHARS_PER_PAGE