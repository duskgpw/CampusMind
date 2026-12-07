"""采集教务/图书馆公开规章与办事指南：优先解析 PDF 附件，其次 HTML 正文。"""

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

SOURCES: list[tuple[str, str, int, str]] = [
    ("https://www.ynufe.edu.cn/jwcgb/fwzn/xsfw.htm", "academic_affairs", 8,
     "选课|学分|考试|学籍|成绩|毕业|学位|重修|辅修|缓考|退学|休学|复学|转专业|证明|流程"),
    ("https://www.ynufe.edu.cn/jwcgb/jwgl/xjxwgl.htm", "student_handbook", 6,
     "学籍|学位|毕业|退学|休学|复学|转专业|细则|办法"),
    ("https://www.ynufe.edu.cn/jwcgb/jwgl/xkyks.htm", "academic_affairs", 4,
     "选课|考试|重修|缓考|成绩|办法"),
    ("https://www.ynufe.edu.cn/jwcgb/jwgl/ksgl.htm", "academic_affairs", 4,
     "考试|违规|成绩|缓考|重修|办法"),
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
}

ANCHOR = re.compile(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', re.S | re.I)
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
            if len(body) > 800 and "附件【" not in body:
                return body
    return ""


def safe(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|\s]+", "_", re.sub(r"\.pdf$", "", name, flags=re.I)).strip("_")[:50]


def main() -> int:
    BASE.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    seq = 40
    ok = fail = 0
    for list_url, category, limit, kw in SOURCES:
        page = get(list_url)
        if not isinstance(page, str):
            print(f"FAIL list {list_url}")
            continue
        pattern = re.compile(kw)
        picked: list[tuple[str, str]] = []
        seen: set[str] = set()
        for href, inner in ANCHOR.findall(page):
            title = html.unescape(re.sub(r"\s+", " ", TAGS.sub("", inner))).strip()
            url = urljoin(list_url, href)
            if "/info/" not in url or url in seen or len(title) < 8 or not pattern.search(title):
                continue
            seen.add(url)
            picked.append((title, url))
            if len(picked) >= limit:
                break

        for title, url in picked:
            detail = get(url)
            if not isinstance(detail, str):
                fail += 1
                print(f"FAIL {title} : 详情页不可达")
                continue

            text = ""
            source_kind = "HTML"
            used_url = url
            parsed = urlparse(url)
            prefix = "/" + parsed.path.strip("/").split("/")[0] + "/"
            pdf_links: list[str] = []
            for href in PDF_HREF.findall(detail):
                href = html.unescape(href)
                if href.startswith("/"):
                    pdf_links.append(f"{parsed.scheme}://{parsed.netloc}{prefix}{href.lstrip('/')}")
                pdf_links.append(urljoin(url, href))
            for pdf_url in dict.fromkeys(pdf_links):
                blob = get(pdf_url, binary=True, referer=url)
                if not blob or not blob[:4].startswith(b"%PDF"):
                    continue
                name = safe(pdf_url.rsplit("/", 1)[-1])
                (RAW_DIR / f"{name}.pdf").write_bytes(blob)
                try:
                    with pymupdf.open(stream=blob, filetype="pdf") as doc:
                        pages = [p.get_text("text").strip() for p in doc]
                except Exception:  # noqa: BLE001
                    continue
                text = "\n\n".join(p for p in pages if p)
                if len(text) > 600:
                    source_kind = "PDF"
                    used_url = pdf_url
                    break

            if not text:
                text = html_body(detail)
                if not text:
                    fail += 1
                    print(f"FAIL {title} : 无有效正文")
                    continue

            seq += 1
            now = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
            filename = f"{category}_{seq:02d}_{safe(title)}.md"
            content = (
                f"# {title}\n\n"
                f"> 来源：{used_url}\n"
                f"> 发布单位：云南财经大学（官方公开网页）\n"
                f"> 采集时间：{now}\n"
                f"> 平台分类：{category}\n"
                f"> 原件格式：{source_kind}\n"
                f"> 处理说明：仅去除导航/脚本/样式，正文保持原样未改写。\n\n---\n\n"
                f"{text}\n"
            )
            (BASE / filename).write_text(content, encoding="utf-8")
            ok += 1
            print(f"OK   [{source_kind}] {filename} ({len(text)} 字符)")
    print(f"\n完成：成功 {ok}，失败 {fail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())