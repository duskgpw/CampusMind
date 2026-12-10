#!/usr/bin/env python3
"""已发布办事指南导出为 campus-data 语料文件（阶段 7 Step 2，QO-17）。

从业务表 ``service_guides`` 读取 PUBLISHED 记录，按 C-CORPUS@1 命名与 6 行
元信息头落盘到 ``campus-data/files/service_guides_<NN>_<title>.md``，正文为
``summary + process_content``，并在正文末尾标注业务表记录来源（id/分类/部门）。

在 api 镜像容器内执行（可访问 postgres）：

    MSYS_NO_PATHCONV=1 docker run --rm --network campusmind_default \
        --env-file .env -v "D:/CampusMind/scripts:/scripts" \
        -v "D:/CampusMind/campus-data:/campus-data" \
        campusmind-api:latest python /scripts/export_guides_corpus.py

先看计划不落盘：追加 ``--dry-run``。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FILES_DIR = Path(os.environ.get("CAMPUS_FILES_DIR", "/campus-data/files"))
if not DEFAULT_FILES_DIR.is_dir():
    DEFAULT_FILES_DIR = REPO_ROOT / "campus-data" / "files"

START_SEQ = 60
CATEGORY_CODE = "service_guides"
PUBLISHER = "云南财经大学（官方公开网页）"
FALLBACK_SOURCE_URL = "https://www.ynufe.edu.cn"
# 容器运行在 UTC，语料「采集时间」按北京时间落盘，与既有语料口径一致
DISPLAY_TZ = timezone(timedelta(hours=8))
UNSAFE_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|\s]+')

QUERY = text(
    """
    SELECT id::text AS id, title, category, department, target_roles,
           summary, process_content, external_link
    FROM service_guides
    WHERE status = 'PUBLISHED'
    ORDER BY sort_order, created_at
    """
)


@dataclass
class Guide:
    id: str
    title: str
    category: str
    department: str
    target_roles: str
    summary: str
    process_content: str
    external_link: str | None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="导出已发布办事指南为语料文件")
    parser.add_argument("--files-dir", type=Path, default=DEFAULT_FILES_DIR)
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", ""),
        help="异步 SQLAlchemy 数据库 URL（默认取环境变量 DATABASE_URL）",
    )
    parser.add_argument("--start-seq", type=int, default=START_SEQ, help="起始文件序号")
    parser.add_argument(
        "--collected-at",
        default=None,
        help="采集时间（YYYY-MM-DD HH:MM），默认当前北京时间",
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印将写出的文件，不落盘")
    return parser.parse_args()


def safe_title(title: str) -> str:
    cleaned = UNSAFE_FILENAME_CHARS.sub("", title)
    return cleaned[:50] or "办事指南"


def build_content(guide: Guide, collected_at: str) -> str:
    source_url = guide.external_link or FALLBACK_SOURCE_URL
    body = guide.process_content.strip()
    summary = (guide.summary or "").strip()
    parts = [f"# {guide.title}", ""]
    parts.extend(
        [
            f"> 来源：{source_url}",
            f"> 发布单位：{PUBLISHER}",
            f"> 采集时间：{collected_at}",
            f"> 平台分类：{CATEGORY_CODE}",
            "> 原件格式：HTML",
            "> 处理说明：仅去除导航/脚本/样式，正文保持原样未改写。",
            "",
            "---",
            "",
        ]
    )
    if summary:
        parts.extend([summary, ""])
    parts.extend(
        [
            body,
            "",
            (
                f"（本文件由业务表 service_guides 记录 id={guide.id} 导出；"
                f"业务分类：{guide.category}；责任部门：{guide.department}；"
                f"适用对象：{guide.target_roles}）"
            ),
        ]
    )
    return "\n".join(parts) + "\n"


async def load_guides(database_url: str) -> list[Guide]:
    engine = create_async_engine(database_url, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            rows = (await conn.execute(QUERY)).mappings().all()
    finally:
        await engine.dispose()
    return [
        Guide(
            id=row["id"],
            title=row["title"],
            category=row["category"],
            department=row["department"],
            target_roles=row["target_roles"],
            summary=row["summary"] or "",
            process_content=row["process_content"],
            external_link=row["external_link"],
        )
        for row in rows
    ]


async def run() -> int:
    args = parse_args()
    if not args.database_url:
        print("[export] 缺少数据库 URL：请传 --database-url 或设置 DATABASE_URL")
        return 2
    files_dir: Path = args.files_dir
    if not files_dir.is_dir():
        print(f"[export] 目录不存在：{files_dir}")
        return 2

    guides = await load_guides(args.database_url)
    if not guides:
        print("[export] service_guides 中没有 PUBLISHED 记录")
        return 1

    collected_at = args.collected_at or datetime.now(DISPLAY_TZ).strftime("%Y-%m-%d %H:%M")
    for offset, guide in enumerate(guides):
        file_name = f"{CATEGORY_CODE}_{args.start_seq + offset}_{safe_title(guide.title)}.md"
        content = build_content(guide, collected_at)
        body_chars = len(guide.summary.strip()) + len(guide.process_content.strip())
        print(f"[export] {file_name}：正文 {body_chars} 字符（summary+process_content），记录 id={guide.id}")
        if args.dry_run:
            continue
        path = files_dir / file_name
        path.write_text(content, encoding="utf-8")
        print(f"         -> {path}（{len(content)} 字符，含元信息头）")
    print(f"[export] 条目 {len(guides)} 条；--dry-run={args.dry_run}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))