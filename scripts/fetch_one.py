"""采集单个/多个详情页正文（PDF 优先，其次 HTML），落盘为 Markdown 语料。

用法：
    python scripts/fetch_one.py <category> <url> [<url> ...]
"""

from __future__ import annotations

import datetime as dt
import html
import pathlib
import re
import sys
from urllib.parse import urljoin, urlparse

import pymupdf
import requests

BASE = pathlib.Path(__file__).resolve().parent.parent / "campus-data" / "files"
RAW_DIR = BASE / "raw"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
}

TITLE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
PDF_HREF = re.compile(r'href="([^"]*(?:\.pdf|download\.jsp)[^"]*)"', re.I)
TAGS = re.compile(r"<[^>]+>")
DROP = re.compile(r"<(script|style|noscript|iframe)[^>]*>.*?</\1>", re.S | re.I)
CONTENT = [
    re.compile(r'<div[^>]*class="[^"]*v_news_content[^"]*"[^>]*>(.*?)</div>\s*(?:<div|<!--)', re.S | re.I),
    re.compile(r'<div[^>]*id="vsb_content"[^>]*>(.*?)</div>\s*(?:<div|<!--)', re.S | re.I),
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


def html_body(raw: str) -> str:
    for pattern in CONTENT:
        match = pattern.search(raw)
        if match:
            body = textify(match.group(1))
            if len(body) > 300:
                return body
    full = textify(raw)
    return full if len(full) > 800 else ""


def safe(name: str) -> str:
    name = re.sub(r"\.pdf$", "", name, flags=re.I)
    return re.sub(r"[\\/:*?\"<>|\s]+", "_", name).strip("_")[:50]


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    category, urls = argv[1], argv[2:]
    BASE.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    seq = 50
    for url in urls:
        detail = get(url)
        if not isinstance(detail, str):
            print(f"FAIL {url} : 不可达")
            continue
        match = TITLE.search(detail)
        title = html.unescape(re.sub(r"\s+", " ", TAGS.sub("", match.group(1)))).strip() if match else url
        title = re.sub(r"[-\|].*$", "", title).strip() or url

        text, kind, used = "", "HTML", url
        parsed = urlparse(url)
        prefix = "/" + parsed.path.strip("/").split("/")[0] + "/"
        candidates: list[str] = []
        for href in PDF_HREF.findall(detail):
            href = html.unescape(href)
            if href.startswith("/"):
                candidates.append(f"{parsed.scheme}://{parsed.netloc}{prefix}{href.lstrip('/')}")
            candidates.append(urljoin(url, href))
        for pdf_url in dict.fromkeys(candidates):
            blob = get(pdf_url, binary=True, referer=url)
            if not blob or not blob[:4].startswith(b"%PDF"):
                continue
            name = safe(pdf_url.rsplit("/", 1)[-1]) or safe(title)
            (RAW_DIR / f"{name}.pdf").write_bytes(blob)
            try:
                with pymupdf.open(stream=blob, filetype="pdf") as doc:
                    pages = [p.get_text("text").strip() for p in doc]
            except Exception:  # noqa: BLE001
                continue
            text = "\n\n".join(p for p in pages if p)
            if len(text) > 600:
                kind, used = "PDF", pdf_url
                break
        if not text:
            text = html_body(detail)

        if not text:
            print(f"FAIL {title} : 无有效正文")
            continue

        seq += 1
        now = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
        filename = f"{category}_{seq:02d}_{safe(title)}.md"
        content = (
            f"# {title}\n\n"
            f"> 来源：{used}\n"
            f"> 发布单位：云南财经大学（官方公开网页）\n"
            f"> 采集时间：{now}\n"
            f"> 平台分类：{category}\n"
            f"> 原件格式：{kind}\n"
            f"> 处理说明：仅去除导航/脚本/样式，正文保持原样未改写。\n\n---\n\n"
            f"{text}\n"
        )
        (BASE / filename).write_text(content, encoding="utf-8")
        print(f"OK [{kind}] {filename} ({len(text)} 字符)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))