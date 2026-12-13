"""文档解析与扫描件防呆（ARCHITECTURE.md §6.1 第 2 步）。

- PDF：PyMuPDF 按页提取并保留页码；
- DOCX：python-docx 段落与表格；
- TXT/MD：UTF-8 优先，GB18030 兼容回退；
- 扫描件判定：平均每页有效字符（去空白）< 20。
"""

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

import fitz  # PyMuPDF
from docx import Document as DocxDocument

SCANNED_DOC_MESSAGE = "文件内容疑似纯图片扫描件，无法提取有效文字，请上传文字版文档"
_SCANNED_MIN_CHARS_PER_PAGE = 20

# DOCX 是 ZIP 容器：解析前校验条目数与解压总量，防 ZIP 炸弹在 worker 内 OOM（S-M12）。
_MAX_DOCX_ENTRIES = 1000
_MAX_DOCX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
_DOCX_STREAM_CHUNK_BYTES = 64 * 1024
# OOXML 有效性：Word 文档必须包含主文档部件。
_DOCX_MAIN_PART = "word/document.xml"

# PDF 页数上限：防超长文档在逐页提取时耗尽内存/CPU。
_MAX_PDF_PAGES = 2000

# 扩展名 → 文件头签名（magic bytes），用于扩展名+内容双校验（S-M11）。
_MAGIC_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "pdf": (b"%PDF",),
    "docx": (b"PK\x03\x04",),
}
# 文本类扩展名不得携带的二进制/其他格式头，防「改后缀」伪造类型。
_BINARY_MAGIC_PREFIXES = (
    b"%PDF",
    b"PK\x03\x04",
    b"\x89PNG",
    b"\xff\xd8\xff",
    b"\x00\x00\x01\x00",
    b"GIF8",
    b"Rar!",
    b"7z\xbc\xaf",
)
_TEXT_EXTS = {"txt", "md"}
_TEXT_MAGIC_CHECK_BYTES = 4096

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INLINE_BLANK_RE = re.compile(r"[ \t]+")


@dataclass
class PageContent:
    page_number: int | None  # 仅 PDF 有原始页码，其余为 None
    text: str


class ScannedDocumentError(Exception):
    """纯图片扫描件，无法提取有效文字。"""


class InvalidContentTypeError(ValueError):
    """文件内容与扩展名不符（疑似伪造类型）。"""


class DocxArchiveTooLargeError(ValueError):
    """DOCX（ZIP）解压总量或条目数超过上限。"""


class PdfPageLimitExceededError(ValueError):
    """PDF 页数超过解析上限。"""


def validate_magic_bytes(data: bytes, file_ext: str) -> None:
    """校验文件头与扩展名一致（扩展名+内容双校验，S-M11）。

    不匹配时抛 InvalidContentTypeError，错误信息明确告知「内容与扩展名不符」。
    """
    ext = file_ext.lower().lstrip(".")
    signatures = _MAGIC_SIGNATURES.get(ext)
    if signatures is not None:
        if not any(data.startswith(sig) for sig in signatures):
            raise InvalidContentTypeError(
                f"文件内容与扩展名 .{ext} 不符，疑似篡改文件类型，已拒绝上传"
            )
        return
    if ext in _TEXT_EXTS:
        head = data[:_TEXT_MAGIC_CHECK_BYTES]
        if head.startswith(_BINARY_MAGIC_PREFIXES) or b"\x00" in head:
            raise InvalidContentTypeError(
                f"文件内容不是纯文本，与扩展名 .{ext} 不符，已拒绝上传"
            )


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
        if doc.page_count > _MAX_PDF_PAGES:
            raise PdfPageLimitExceededError(
                f"PDF 页数（{doc.page_count}）超过上限（{_MAX_PDF_PAGES}），已判定处理失败"
            )
        for page_no, page in enumerate(doc, start=1):
            pages.append(PageContent(page_number=page_no, text=page.get_text("text")))
    return pages


def _assert_docx_limits(path: Path) -> None:
    """解析前校验 OOXML 核心条目并按实际解压字节流式累计（S-M12）。

    只信任实际解压出的字节数，不依赖中央目录声明的 ``entry.file_size``：
    伪造该字段的 ZIP 炸弹仍会在累计超过上限时被中断。
    """
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > _MAX_DOCX_ENTRIES:
                raise DocxArchiveTooLargeError(
                    f"DOCX 内部条目数（{len(entries)}）超过上限（{_MAX_DOCX_ENTRIES}），"
                    "疑似异常压缩包，已判定处理失败"
                )
            if _DOCX_MAIN_PART not in {entry.filename for entry in entries}:
                raise InvalidContentTypeError(
                    f"DOCX 缺少 {_DOCX_MAIN_PART} 核心条目，不是有效的 Word 文档，已拒绝处理"
                )
            total = 0
            for entry in entries:
                if entry.is_dir():
                    continue
                with archive.open(entry) as stream:
                    while True:
                        chunk = stream.read(_DOCX_STREAM_CHUNK_BYTES)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > _MAX_DOCX_UNCOMPRESSED_BYTES:
                            raise DocxArchiveTooLargeError(
                                "DOCX 解压后体积超过上限，疑似压缩炸弹，已判定处理失败"
                            )
    except zipfile.BadZipFile as exc:
        raise InvalidContentTypeError(
            "DOCX 文件已损坏或不是有效的 Office 文档"
        ) from exc


def _extract_docx(path: Path) -> str:
    _assert_docx_limits(path)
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