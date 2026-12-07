"""从指定入口页提取候选详情页链接（供语料采集筛选）。"""

from __future__ import annotations

import re
import sys
from urllib.parse import urljoin

import requests

ENTRIES = [
    "https://www.ynufe.edu.cn/jwcgb/",
    "http://lib.ynufe.edu.cn",
    "https://bkzsb.ynufe.cloud/",
    "https://www.ynufe.edu.cn/xyfw.htm",
]

KEYWORDS = (
    "选课|学分|考试|学籍|成绩|毕业|学位|重修|辅修|评教|缓考|退学|休学|复学|转专业|"
    "学生手册|奖助|奖学金|助学金|贷款|勤工|宿舍|校园卡|一卡通|借阅|开馆|新生|证明|"
    "办事指南|服务指南|规章制度|管理办法|规定"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
}

ANCHOR = re.compile(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', re.S | re.I)
TAGS = re.compile(r"<[^>]+>")


def main() -> int:
    pattern = re.compile(KEYWORDS)
    seen: set[str] = set()
    for entry in ENTRIES:
        try:
            resp = requests.get(entry, headers=HEADERS, timeout=25)
        except Exception as exc:  # noqa: BLE001
            print(f"# FAIL {entry}: {type(exc).__name__}: {exc}")
            continue
        if resp.encoding and resp.encoding.lower() in {"iso-8859-1", "ascii"}:
            resp.encoding = resp.apparent_encoding or "utf-8"
        print(f"# {entry} -> HTTP {resp.status_code}")
        for href, inner in ANCHOR.findall(resp.text):
            title = TAGS.sub("", inner).strip()
            title = re.sub(r"\s+", " ", title)
            if not title or len(title) < 4:
                continue
            if not pattern.search(title) and not pattern.search(href):
                continue
            url = urljoin(entry, href)
            if url in seen:
                continue
            seen.add(url)
            print(f"{title}\t{url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())