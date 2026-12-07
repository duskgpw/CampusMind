"""批量采集云南财经大学公开页面语料并落盘为 Markdown。

用法：
    python scripts/fetch_corpus.py            # 抓取 TARGETS 全部未完成项
    python scripts/fetch_corpus.py --force     # 覆盖已存在文件

只做格式规整（去脚本/样式/标签、压缩空白），不改写原文语义。
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import pathlib
import re
import sys

import requests

OUT_DIR = pathlib.Path(__file__).resolve().parent.parent / "campus-data" / "files"

TARGETS: list[tuple[str, str, str, str]] = [
    # (文件名, 标题, URL, 分类)
    ("school_overview_02_历史沿革.md", "云南财经大学历史沿革", "https://www.ynufe.edu.cn/xxgk/lsyg.htm", "school_overview"),
    ("school_overview_03_职能部门一览.md", "云南财经大学职能部门一览", "https://www.ynufe.edu.cn/jgsz/znbm.htm", "school_overview"),
    ("colleges_05_教学部门一览.md", "云南财经大学教学部门一览", "https://www.ynufe.edu.cn/jgsz/jxbm.htm", "colleges"),
    ("life_service_06_后勤资产与校园服务.md", "云南财经大学后勤资产与校园服务", "https://www.ynufe.edu.cn/jgsz/hqzc.htm", "life_service"),
    ("life_service_07_校园服务入口指南.md", "云南财经大学校园服务入口指南", "https://www.ynufe.edu.cn/xyfw.htm", "life_service"),
    ("academic_affairs_08_教务处门户.md", "云南财经大学教务处（本科教学管理）门户", "https://www.ynufe.edu.cn/jwcgb/", "academic_affairs"),
    ("life_service_09_图书馆门户与使用指南.md", "云南财经大学图书馆门户与服务", "http://lib.ynufe.edu.cn", "life_service"),
    ("service_guides_10_本科招生学校概况.md", "云南财经大学本科招生·学校概况", "https://bkzsb.ynufe.cloud/ourschool", "service_guides"),
    ("colleges_11_本科专业简介目录.md", "云南财经大学本科专业简介目录", "https://bkzsb.ynufe.cloud/majorList", "colleges"),
    ("service_guides_12_本科招生简章.md", "云南财经大学本科招生简章", "https://bkzsb.ynufe.cloud/recruitBrochure", "service_guides"),
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
}

DROP_BLOCKS = re.compile(
    r"<(script|style|noscript|iframe|nav|footer|header)[^>]*>.*?</\1>",
    re.S | re.I,
)
TAG = re.compile(r"<[^>]+>")
BLANK = re.compile(r"\n{3,}")
SPACES = re.compile(r"[ \t\u3000]{2,}")


def html_to_text(raw: str) -> str:
    cleaned = DROP_BLOCKS.sub("\n", raw)
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"</(p|div|li|tr|h[1-6])>", "\n", cleaned, flags=re.I)
    text = TAG.sub("", cleaned)
    text = html.unescape(text)
    text = SPACES.sub(" ", text)
    text = "\n".join(line.strip() for line in text.splitlines())
    return BLANK.sub("\n\n", text).strip()


def fetch(filename: str, title: str, url: str, category: str, force: bool) -> str:
    target = OUT_DIR / filename
    if target.exists() and not force:
        return f"SKIP  {filename} (已存在)"

    try:
        resp = requests.get(url, headers=HEADERS, timeout=25)
    except Exception as exc:  # noqa: BLE001
        return f"FAIL  {filename} <- {url} : {type(exc).__name__}: {exc}"

    if resp.status_code != 200:
        return f"FAIL  {filename} <- {url} : HTTP {resp.status_code}"

    if not resp.encoding or resp.encoding.lower() in {"iso-8859-1", "ascii"}:
        resp.encoding = resp.apparent_encoding or "utf-8"
    body = html_to_text(resp.text)
    if len(body) < 200:
        return f"FAIL  {filename} <- {url} : 正文过短 ({len(body)} 字符)"

    now = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    header = (
        f"# {title}\n\n"
        f"> 来源：{url}\n"
        f"> 发布单位：云南财经大学（官方公开网页）\n"
        f"> 采集时间：{now}\n"
        f"> 平台分类：{category}\n"
        f"> 处理说明：仅去除导航/脚本/样式，正文保持原样未改写。\n\n"
        f"---\n\n"
    )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    target.write_text(header + body + "\n", encoding="utf-8")
    return f"OK    {filename} ({len(body)} 字符)"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    failed = 0
    for filename, title, url, category in TARGETS:
        line = fetch(filename, title, url, category, args.force)
        print(line)
        if line.startswith("FAIL"):
            failed += 1
    print(f"\n完成：成功/跳过 {len(TARGETS) - failed}，失败 {failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())