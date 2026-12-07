"""为早期语料补齐 C-CORPUS@1 要求的「原件格式」元信息行（幂等）。

用法：python scripts/backfill_corpus_meta.py [--format HTML]
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys

FILES_DIR = pathlib.Path(__file__).resolve().parent.parent / "campus-data" / "files"
CATEGORY_LINE = re.compile(r"^> 平台分类：", re.M)
FORMAT_LINE = re.compile(r"^> 原件格式：", re.M)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--format", default="HTML", choices=["HTML", "PDF"])
    args = parser.parse_args(argv[1:])

    patched = skipped = 0
    for path in sorted(FILES_DIR.glob("*.md")):
        if path.name.startswith("_"):
            continue
        text = path.read_text(encoding="utf-8")
        if FORMAT_LINE.search(text):
            skipped += 1
            continue
        match = CATEGORY_LINE.search(text)
        if not match:
            print(f"WARN {path.name} 缺少「平台分类」行，跳过")
            continue
        line_end = text.find("\n", match.start())
        if line_end < 0:
            print(f"WARN {path.name} 元信息块异常，跳过")
            continue
        text = text[: line_end + 1] + f"> 原件格式：{args.format}\n" + text[line_end + 1 :]
        path.write_text(text, encoding="utf-8")
        patched += 1
        print(f"PATCH {path.name}")
    print(f"\n完成：补齐 {patched}，已有格式行 {skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))