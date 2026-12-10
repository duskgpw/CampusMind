#!/usr/bin/env python3
"""扫描 campus-data/files 下语料文件的元信息头，重写 README 的「三、来源登记台账」。

用法：python scripts/sync_corpus_ledger.py
幂等：重复运行结果一致；未识别分类或缺元信息的文件不计入台账并打印 WARN。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FILES_DIR = PROJECT_ROOT / "campus-data" / "files"
README_PATH = PROJECT_ROOT / "campus-data" / "README.md"

CATEGORIES = (
    "school_overview",
    "colleges",
    "academic_affairs",
    "student_handbook",
    "aid_policy",
    "life_service",
    "service_guides",
)
REQUIRED_META = ("来源", "发布单位", "采集时间", "平台分类", "原件格式", "处理说明")
FILENAME_RE = re.compile(r"^(?P<category>[a-z_]+)_(?P<seq>\d{2})_(?P<title>.+)\.md$")
META_RE = re.compile(r"^>\s*([^：:]+)[：:]\s*(.*)$")
SECTION_TITLE = "## 三、来源登记台账"
# 元信息块位于文件头，向后多看几行以容忍空行与 H1 间隔
HEADER_SCAN_LINES = 40


def parse_meta(text: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    for line in text.splitlines()[:HEADER_SCAN_LINES]:
        matched = META_RE.match(line.strip())
        if not matched:
            continue
        key, value = matched.group(1).strip(), matched.group(2).strip()
        if key in REQUIRED_META and key not in meta:
            meta[key] = value
    return meta


def parse_h1_title(text: str) -> str | None:
    for line in text.splitlines()[:HEADER_SCAN_LINES]:
        stripped = line.strip()
        if stripped.startswith("# ") and not stripped.startswith("## "):
            return stripped[2:].strip() or None
    return None


def cell(value: str) -> str:
    return value.replace("\r", " ").replace("\n", " ").replace("|", "\\|").strip()


def collect_rows() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for path in sorted(FILES_DIR.glob("*.md")):
        if path.name.startswith("_"):
            continue
        matched = FILENAME_RE.match(path.name)
        if not matched or matched.group("category") not in CATEGORIES:
            print(f"WARN {path.name} 无法解析分类", file=sys.stdout)
            continue

        text = path.read_text(encoding="utf-8", errors="replace")
        meta = parse_meta(text)
        missing = [key for key in REQUIRED_META if not meta.get(key)]
        if missing:
            print(f"WARN {path.name} 缺少元信息", file=sys.stdout)
            continue

        category = matched.group("category")
        title = parse_h1_title(text) or matched.group("title")
        collected_at = meta["采集时间"]
        date_matched = re.match(r"\d{4}-\d{2}-\d{2}", collected_at)
        rows.append(
            {
                "file": path.name,
                "title": title,
                "url": meta["来源"],
                "date": date_matched.group(0) if date_matched else collected_at,
                "format": meta["原件格式"],
                "category": category,
                "seq": matched.group("seq"),
            }
        )

    rows.sort(key=lambda row: (CATEGORIES.index(row["category"]), row["seq"], row["file"]))
    return rows


def build_section(rows: list[dict[str, str]]) -> list[str]:
    counts = {category: 0 for category in CATEGORIES}
    for row in rows:
        counts[row["category"]] += 1
    summary = ", ".join(f"{category}={counts[category]}" for category in CATEGORIES)

    lines = [
        SECTION_TITLE,
        "",
        "> 本台账由 `scripts/sync_corpus_ledger.py` 扫描 `campus-data/files/*.md` 元信息头自动生成；"
        "新增或更新语料后重跑脚本同步，请勿手工编辑表格。",
        "> **序号口径**：文件名中的两位序号 `<NN>` 在同一分类内唯一（C-CORPUS@1）；"
        "跨分类允许同号，全局唯一性由本表「序号」列保证。",
        f"> 已采集 {len(rows)} 份（按分类：{summary}）",
        "",
        "| 序号 | 语料文件 | 资料名称 | 来源 URL | 获取日期 | 格式 | 拟入库分类 | 采集状态 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for index, row in enumerate(rows, start=1):
        lines.append(
            "| {index} | {file} | {title} | {url} | {date} | {format} | {category} | 已采集 |".format(
                index=index,
                file=cell(row["file"]),
                title=cell(row["title"]),
                url=cell(row["url"]),
                date=cell(row["date"]),
                format=cell(row["format"]),
                category=row["category"],
            )
        )
    lines.extend(["", "---", ""])
    return lines


def rewrite_readme(rows: list[dict[str, str]]) -> None:
    original = README_PATH.read_text(encoding="utf-8")
    lines = original.splitlines()

    start = next((i for i, line in enumerate(lines) if line.startswith(SECTION_TITLE)), None)
    if start is None:
        raise SystemExit(f"ERROR {README_PATH} 未找到「{SECTION_TITLE}」章节")
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )

    merged = lines[:start] + build_section(rows) + lines[end:]
    README_PATH.write_text("\n".join(merged) + "\n", encoding="utf-8")


def main() -> int:
    if not FILES_DIR.is_dir():
        print(f"ERROR 语料目录不存在：{FILES_DIR}")
        return 1
    rows = collect_rows()
    rewrite_readme(rows)
    counts = {category: 0 for category in CATEGORIES}
    for row in rows:
        counts[row["category"]] += 1
    detail = ", ".join(f"{category}={counts[category]}" for category in CATEGORIES)
    print(f"OK 已同步 {len(rows)} 行台账至 {README_PATH}（按分类：{detail}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())