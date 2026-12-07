"""采集阶段 7 评测所需 P0 语料（学生手册/学籍/选课/校历/宿舍/校园网/一卡通等主题）。

复用 fetch_one / fetch_pdf_corpus 的 PDF-优先策略：先取详情页，依次尝试
download.jsp 附件（需带详情页 Referer）→ /__local 内嵌 PDF → 直链 PDF，
均失败再退化为 HTML 正文。落盘为带 6 行引用块的 Markdown，PDF 原件存 raw/。

用法：
    python scripts/fetch_p0_corpus.py
    python scripts/fetch_p0_corpus.py --only handbook,cale
"""

from __future__ import annotations

import datetime as dt
import html
import pathlib
import re
import sys

import pymupdf
import requests

BASE = pathlib.Path(__file__).resolve().parent.parent / "campus-data" / "files"
RAW_DIR = BASE / "raw"
GAP_FILE = BASE / "_缺口清单.md"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
}

PDF_HREF = re.compile(r'href="([^"]*(?:\.pdf|download\.jsp)[^"]*)"', re.I)
LOCAL_PDF = re.compile(r'showVsbpdfIframe\("([^"]+\.pdf)"', re.I)
TITLE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
VNC = re.compile(r'<div class="v_news_content">(.*?)</div>\s*</div>', re.S | re.I)
TAGS = re.compile(r"<[^>]+>")
DROP = re.compile(r"<(script|style|noscript|iframe)[^>]*>.*?</\1>", re.S | re.I)

MIN_BODY = 300
MAX_TITLE = 50

# (key, category, seq, 详情页 URL)
SOURCES: list[tuple[str, str, int, str]] = [
    ("handbook", "student_handbook", 53,
     "https://www.ynufe.edu.cn/xsc/info/1151/18886.htm"),
    ("xiaoli", "academic_affairs", 54,
     "https://www.ynufe.edu.cn/jwcgb/info/1049/4801.htm"),
    ("charge", "life_service", 55,
     "http://www.ynufe.edu.cn/cwc/info/1311/2562.htm"),
    ("contacts", "life_service", 56,
     "https://www.ynufe.edu.cn/anxq/info/1025/5426.htm"),
    ("anxq_guide", "life_service", 57,
     "https://www.ynufe.edu.cn/anxq/info/1022/5636.htm"),
    ("discipline", "student_handbook", 58,
     "https://www.ynufe.edu.cn/xsc/info/1391/17876.htm"),
    ("xueji", "student_handbook", 59,
     "https://www.ynufe.edu.cn/jwcgb/info/1027/1801.htm"),
    ("xuanke", "academic_affairs", 60,
     "https://www.ynufe.edu.cn/jwcgb/info/1025/1781.htm"),
    ("zhuanye", "academic_affairs", 61,
     "https://www.ynufe.edu.cn/jwcgb/info/1049/39141.htm"),
]

# 契约要求补齐的 P0 主题 →（负责该主题的采集 key，已尝试入口 URL）
TOPICS: list[tuple[str, str, str]] = [
    ("本科生学生手册", "handbook", "https://www.ynufe.edu.cn/xsc/info/1151/18886.htm"),
    ("学籍管理实施细则", "xueji", "https://www.ynufe.edu.cn/jwcgb/info/1027/1801.htm"),
    ("选课管理办法", "xuanke", "https://www.ynufe.edu.cn/jwcgb/info/1025/1781.htm"),
    ("转专业管理规定", "zhuanye",
     "https://www.ynufe.edu.cn/jwcgb/info/1049/39141.htm; "
     "https://www.ynufe.edu.cn/jwcgb/jwgl/xjxwgl.htm; https://www.ynufe.edu.cn/jwcgb/tzgg.htm"),
    ("学年校历", "xiaoli", "https://www.ynufe.edu.cn/jwcgb/info/1049/4801.htm"),
    ("宿舍、公寓作息与熄灯热水时段", "",
     "https://www.ynufe.edu.cn/anxq/gzzd.htm; https://www.ynufe.edu.cn/xsc/xssw1/tzgg.htm"),
    ("校园网认证与故障报修部门", "",
     "https://www.ynufe.edu.cn/xxglzx/gzzd.htm; https://www.ynufe.edu.cn/xxglzx/index.htm"),
    ("一卡通（校园卡）挂失补办与缴费", "",
     "http://hcrsp.ynufe.edu.cn; http://www.ynufe.edu.cn/cwc/fwzn1.htm"),
]


def get(url: str, *, binary: bool = False, referer: str | None = None):
    headers = dict(HEADERS)
    if referer:
        headers["Referer"] = referer
    try:
        resp = requests.get(url, headers=headers, timeout=40)
    except Exception:  # noqa: BLE001
        return None
    if resp.status_code != 200:
        return None
    if binary:
        return resp.content
    if not resp.encoding or resp.encoding.lower() in {"iso-8859-1", "ascii"}:
        resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text


def textify(raw: str) -> str:
    s = DROP.sub("\n", raw)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</(p|div|li|tr|h[1-6]|td)>", "\n", s, flags=re.I)
    s = html.unescape(TAGS.sub("", s))
    s = re.sub(r"[ \t\u3000]{2,}", " ", s)
    s = "\n".join(line.strip() for line in s.splitlines())
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def safe(name: str) -> str:
    name = re.sub(r"\.pdf$", "", name, flags=re.I)
    return re.sub(r"[\\/:*?\"<>|\s]+", "_", name).strip("_")[:MAX_TITLE]


def parse_title(detail: str, url: str) -> str:
    match = VNC.search(detail)
    if match:
        first = textify(match.group(1)).splitlines()
        if first and len(first[0]) >= 8:
            return first[0]
    match = TITLE.search(detail)
    if match:
        title = re.sub(r"\s+", " ", TAGS.sub("", match.group(1))).strip()
        return re.sub(r"[-|].*$", "", title).strip()
    return url


def pdf_candidates(detail: str, url: str) -> list[str]:
    """收集候选 PDF：download.jsp 附件 → /__local 内嵌 PDF → 直链 .pdf。"""
    out: list[str] = []
    for href in PDF_HREF.findall(detail):
        href = html.unescape(href)
        if href.startswith("/"):
            out.append(url[: url.index("/", 8)] + href)
        elif not href.startswith("http"):
            out.append(url.rsplit("/", 1)[0] + "/" + href)
        else:
            out.append(href)
    for href in LOCAL_PDF.findall(detail):
        out.append(url[: url.index("/", 8)] + html.unescape(href))
    return list(dict.fromkeys(out))


def fetch_pdf(url: str, referer: str) -> tuple[str, pymupdf.Document] | None:
    blob = get(url, binary=True, referer=referer)
    if not blob or not blob[:4].startswith(b"%PDF"):
        return None
    try:
        doc = pymupdf.open(stream=blob, filetype="pdf")
    except Exception:  # noqa: BLE001
        return None
    text = "\n\n".join(p.get_text("text").strip() for p in doc)
    text = text.strip()
    return text, doc


def write_corpus(category: str, seq: int, title: str, used_url: str, kind: str, text: str) -> pathlib.Path:
    now = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    filename = f"{category}_{seq:02d}_{safe(title)}.md"
    content = (
        f"# {title}\n\n"
        f"> 来源：{used_url}\n"
        f"> 发布单位：云南财经大学（官方公开网页）\n"
        f"> 采集时间：{now}\n"
        f"> 平台分类：{category}\n"
        f"> 原件格式：{kind}\n"
        f"> 处理说明：仅去除导航/脚本/样式，正文保持原样未改写。\n\n---\n\n"
        f"{text}\n"
    )
    path = BASE / filename
    path.write_text(content, encoding="utf-8")
    return path


def collect_one(key: str, category: str, seq: int, url: str) -> tuple[bool, str]:
    detail = get(url)
    if not isinstance(detail, str):
        return False, "详情页不可达"
    title = parse_title(detail, url)

    scanned = False
    for pdf_url in pdf_candidates(detail, url):
        result = fetch_pdf(pdf_url, url)
        if not result:
            continue
        text, doc = result
        doc.close()
        if len(text) <= MIN_BODY:
            scanned = True
            continue
        raw_name = safe(title) or safe(pdf_url.rsplit("/", 1)[-1].split("?")[0])
        (RAW_DIR / f"{raw_name}.pdf").write_bytes(
            get(pdf_url, binary=True, referer=url) or b""
        )
        path = write_corpus(category, seq, title, pdf_url, "PDF", text)
        return True, f"OK [{key}] {path.name} ({len(text)} 字符)"

    match = VNC.search(detail)
    body = textify(match.group(1)) if match else ""
    if len(body) <= MIN_BODY:
        if scanned:
            return False, "PDF 附件为扫描件（无文字层），无法抽取正文"
        return False, "无有效正文（正文页为空或缺附件）"
    path = write_corpus(category, seq, title, url, "HTML", body)
    return True, f"OK [{key}] {path.name} ({len(body)} 字符)"


def write_gaps(rows: list[tuple[str, str, str]]) -> None:
    lines = [
        "# P0 语料缺口清单（阶段 7 · Step 2 · T1）",
        "",
        f"> 生成时间：{dt.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M')}",
        "> 说明：仅记录官网未能取得有效正文的主题，未伪造任何内容。",
        "",
        "| 主题 | 已尝试 URL | 失败原因 | 后续计划 |",
        "| --- | --- | --- | --- |",
    ]
    for topic, urls, reason in rows:
        lines.append(f"| {topic} | {urls} | {reason} | 待官网补充正文或改由学生手册 PDF 条款覆盖 |")
    GAP_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    BASE.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    only: set[str] = set()
    if "--only" in argv:
        idx = argv.index("--only")
        only = {k.strip() for k in argv[idx + 1].split(",") if k.strip()}

    ok: list[str] = []
    failures: dict[str, str] = {}
    for key, category, seq, url in SOURCES:
        if only and key not in only:
            continue
        success, message = collect_one(key, category, seq, url)
        print(message)
        if success:
            ok.append(key)
        else:
            failures[key] = message

    failed: list[tuple[str, str, str]] = []
    for topic, key, urls in TOPICS:
        if key in ok:
            continue
        reason = failures.get(
            key, "官网未检索到该主题的独立正文或 PDF 原件"
        ) if key else "官网未检索到该主题的独立正文或 PDF 原件"
        failed.append((topic, urls, reason))

    if not only:
        write_gaps(failed)
        print(f"缺口 {len(failed)} 项已写入 {GAP_FILE.relative_to(BASE.parent.parent)}")
    print(f"完成：成功 {len(ok)}，缺口 {len(failed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))