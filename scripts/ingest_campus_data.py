#!/usr/bin/env python3
"""校园语料一键批量入库脚本（阶段 7 Step 2）。

扫描 campus-data/files/ 下的 .md/.pdf/.docx/.txt，按文件名前缀/关键词映射知识
分类，按 campus-data/README.md 台账回填来源 URL，登录管理员后调用
POST /api/v1/admin/knowledge/documents 上传，并轮询至 processing_status 为
READY / FAILED，逐文件打印最终状态。

依赖后端运行中的 api（默认容器内地址 http://campusmind-api:8000）。
在 api 镜像容器内执行的推荐方式：

    docker run --rm --network campusmind_default --env-file .env \
        -v "D:/CampusMind/scripts:/scripts" \
        -v "D:/CampusMind/campus-data:/campus-data" \
        campusmind-api:latest python /scripts/ingest_campus_data.py --dry-run

    # 去掉 --dry-run 即真实上传
    docker run --rm --network campusmind_default --env-file .env \
        -v "D:/CampusMind/scripts:/scripts" \
        -v "D:/CampusMind/campus-data:/campus-data" \
        campusmind-api:latest python /scripts/ingest_campus_data.py

    # 只读对账：输出本地文件 / 后端文档 / 切片数 / 状态清单，不修改任何数据
    docker run --rm --network campusmind_default --env-file .env \
        -v "D:/CampusMind/scripts:/scripts" \
        -v "D:/CampusMind/campus-data:/campus-data" \
        campusmind-api:latest python /scripts/ingest_campus_data.py --verify

在宿主机执行需自行安装 httpx，并把 --api 指向 http://localhost:8000。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FILES_DIR = Path(os.environ.get("CAMPUS_FILES_DIR", "/campus-data/files"))
if not DEFAULT_FILES_DIR.is_dir():
    DEFAULT_FILES_DIR = REPO_ROOT / "campus-data" / "files"

SUPPORTED_EXTS = {".md", ".pdf", ".docx", ".txt"}
PUBLISHER = "云南财经大学"
DEFAULT_SOURCE_URL = "https://www.ynufe.edu.cn"
DEFAULT_API_BASE = os.environ.get("CAMPUS_API_BASE", "http://campusmind-api:8000")
DEFAULT_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@ynufe.edu.cn")
DEFAULT_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin123456")
FINAL_STATUSES = {"READY", "FAILED"}
VERIFY_PAGE_SIZE = 100
# --verify 分页上限，防止后端异常时无限翻页
VERIFY_MAX_PAGES = 50

CATEGORY_CODES = {
    "academic_affairs",
    "student_handbook",
    "aid_policy",
    "life_service",
    "service_guides",
    "school_overview",
    "colleges",
}

# 顺序敏感：办事/证明/缴费类关键词必须先于生活服务、教务类判断
CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("school_overview", ("学校概况", "学校简介", "历史沿革", "校史", "办学定位", "组织机构")),
    ("colleges", ("学院院系", "院系设置", "学院介绍", "学院简介", "专业目录", "专业设置")),
    ("student_handbook", ("学生手册", "行为规范", "违纪处分", "奖惩办法")),
    ("aid_policy", ("奖助", "奖学金", "助学金", "助学贷款", "勤工助学", "资助政策")),
    (
        "service_guides",
        ("办事指南", "办理指南", "补办", "开具", "证明", "缴费", "报到", "入学须知", "办事流程"),
    ),
    ("life_service", ("宿舍", "住宿", "食堂", "校园卡", "一卡通", "网络", "图书馆", "借阅", "生活服务")),
    ("academic_affairs", ("教务", "校历", "选课", "学分", "考试", "成绩", "学籍", "教学管理")),
]

LEDGER_CATEGORY_CODES = {
    "学校概况": "school_overview",
    "学院院系": "colleges",
    "教务管理": "academic_affairs",
    "学生手册": "student_handbook",
    "奖助政策": "aid_policy",
    "生活服务": "life_service",
    "办事指南": "service_guides",
}


@dataclass
class LedgerRow:
    name: str
    url: str
    category_code: str | None


@dataclass
class FilePlan:
    path: Path
    title: str
    category_code: str
    category_source: str
    source_url: str
    ledger_name: str | None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="CampusMind 校园语料批量入库")
    parser.add_argument("--files-dir", type=Path, default=DEFAULT_FILES_DIR)
    parser.add_argument(
        "--ledger",
        type=Path,
        default=None,
        help="来源台账（默认 files-dir 上级目录的 README.md）",
    )
    parser.add_argument("--api", default=DEFAULT_API_BASE, help="后端根地址")
    parser.add_argument("--email", default=DEFAULT_EMAIL)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    parser.add_argument(
        "--poll-timeout", type=float, default=300.0, help="单个文档等待 READY/FAILED 的秒数"
    )
    parser.add_argument("--poll-interval", type=float, default=3.0)
    parser.add_argument("--dry-run", action="store_true", help="只打印映射计划，不上传")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="只读对账：输出文件/文档/切片/状态清单，不修改任何数据",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="跳过后端已存在同名且 READY 的文档",
    )
    return parser.parse_args()


def _normalize(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", text).lower()


def _lcs_length(a: str, b: str) -> int:
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for ch in a:
        cur = [0] * (len(b) + 1)
        for j, other in enumerate(b, start=1):
            if ch == other:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def load_ledger(path: Path) -> list[LedgerRow]:
    if not path.is_file():
        return []
    rows: list[LedgerRow] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 7 or not cells[0].isdigit():
            continue
        name = cells[1]
        # 台账列顺序：序号|语料文件|资料名称|来源URL|获取日期|格式|拟入库分类|采集状态
        url = ""
        category_code = ""
        for cell in cells[2:]:
            if not url:
                url_match = re.match(r"https?://[^\s（(，,]+", cell)
                if url_match:
                    url = url_match.group(0)
                    continue
            if not category_code and cell in CATEGORY_CODES:
                category_code = cell
        if not url:
            continue
        rows.append(LedgerRow(name=name, url=url, category_code=category_code or None))
    return rows


def read_source_url(path: Path) -> str | None:
    """优先从语料文件头「> 来源：URL」读取来源（C-CORPUS@1），失败返回 None。"""
    if path.suffix.lower() != ".md":
        return None
    try:
        with path.open(encoding="utf-8", errors="ignore") as handle:
            for _ in range(40):
                line = handle.readline()
                if not line:
                    break
                match = re.match(r"^>\s*来源：\s*(https?://\S+)", line.strip())
                if match:
                    return match.group(1)
    except OSError:
        return None
    return None


def match_ledger(stem: str, ledger: list[LedgerRow]) -> LedgerRow | None:
    """按文件名与资料名称的最长公共子串匹配（≥4 个有效字符），取最优行。"""
    normalized_stem = _normalize(stem)
    best: LedgerRow | None = None
    best_len = 0
    for row in ledger:
        score = _lcs_length(normalized_stem, _normalize(row.name))
        if score > best_len:
            best, best_len = row, score
    return best if best_len >= 4 else None


def resolve_category(file_name: str, ledger_row: LedgerRow | None) -> tuple[str, str]:
    lower = file_name.lower()
    for code in sorted(CATEGORY_CODES, key=len, reverse=True):
        if lower.startswith(code + "_") or lower.startswith(code + "-"):
            return code, "filename-prefix"
    for code, keywords in CATEGORY_KEYWORDS:
        if any(keyword in file_name for keyword in keywords):
            return code, "filename-keyword"
    if ledger_row is not None and ledger_row.category_code:
        return ledger_row.category_code, "ledger-category"
    return "service_guides", "default"


def build_title(stem: str) -> str:
    title = re.sub(r"^[A-Za-z][A-Za-z_\-]*_\d+_", "", stem)
    title = title.replace("_", " ").strip()
    return (title or stem)[:255]


def build_plan(files_dir: Path, ledger: list[LedgerRow]) -> list[FilePlan]:
    plans: list[FilePlan] = []
    for path in sorted(files_dir.iterdir()):
        if not path.is_file() or path.name.startswith((".", "_")):
            continue
        if path.suffix.lower() not in SUPPORTED_EXTS:
            continue
        stem = path.stem
        ledger_row = match_ledger(stem, ledger)
        category_code, category_source = resolve_category(path.name, ledger_row)
        plans.append(
            FilePlan(
                path=path,
                title=build_title(stem),
                category_code=category_code,
                category_source=category_source,
                source_url=read_source_url(path)
                or (ledger_row.url if ledger_row else DEFAULT_SOURCE_URL),
                ledger_name=ledger_row.name if ledger_row else None,
            )
        )
    return plans


def unwrap(response: httpx.Response) -> dict:
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError(f"HTTP {response.status_code} 非 JSON 响应：{response.text[:200]}") from exc
    if response.status_code >= 400 or payload.get("code") not in (None, "OK"):
        raise RuntimeError(
            f"HTTP {response.status_code} code={payload.get('code')} message={payload.get('message')}"
        )
    return payload


def login(client: httpx.Client, email: str, password: str) -> str:
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    data = unwrap(response).get("data") or {}
    token = data.get("access_token")
    if not token:
        raise RuntimeError("登录响应缺少 access_token")
    return token


def list_categories(client: httpx.Client, token: str) -> dict[str, str]:
    response = client.get(
        "/api/v1/admin/knowledge/categories",
        headers={"Authorization": f"Bearer {token}"},
    )
    data = unwrap(response).get("data") or []
    return {item["code"]: item["id"] for item in data}


def existing_titles(client: httpx.Client, token: str, title: str) -> set[str]:
    response = client.get(
        "/api/v1/admin/knowledge/documents",
        headers={"Authorization": f"Bearer {token}"},
        params={"keyword": title, "page": 1, "page_size": 100},
    )
    items = (unwrap(response).get("data") or {}).get("items") or []
    return {
        item["title"]
        for item in items
        if item.get("processing_status") == "READY" and item.get("title") == title
    }


def upload(
    client: httpx.Client,
    token: str,
    plan: FilePlan,
    category_id: str | None,
) -> str:
    headers = {"Authorization": f"Bearer {token}"}
    data = {
        "title": plan.title,
        "publisher": PUBLISHER,
        "source_url": plan.source_url,
        "effective_status": "ACTIVE",
    }
    if category_id:
        data["category_id"] = category_id
    with plan.path.open("rb") as fh:
        response = client.post(
            "/api/v1/admin/knowledge/documents",
            headers=headers,
            data=data,
            files={"file": (plan.path.name, fh)},
            timeout=180.0,
        )
    document = unwrap(response).get("data") or {}
    document_id = document.get("id")
    if not document_id:
        raise RuntimeError("上传响应缺少文档 id")
    return document_id


def poll_document(
    client: httpx.Client,
    token: str,
    document_id: str,
    timeout: float,
    interval: float,
) -> dict:
    deadline = time.monotonic() + timeout
    headers = {"Authorization": f"Bearer {token}"}
    while True:
        response = client.get(
            f"/api/v1/admin/knowledge/documents/{document_id}", headers=headers
        )
        document = unwrap(response).get("data") or {}
        status = document.get("processing_status")
        if status in FINAL_STATUSES:
            return document
        if time.monotonic() >= deadline:
            document["processing_status"] = f"TIMEOUT({status})"
            return document
        time.sleep(interval)


def fetch_all_documents(client: httpx.Client, token: str) -> list[dict]:
    """分页拉取全部知识文档（只读）。"""
    headers = {"Authorization": f"Bearer {token}"}
    documents: list[dict] = []
    for page in range(1, VERIFY_MAX_PAGES + 1):
        response = client.get(
            "/api/v1/admin/knowledge/documents",
            headers=headers,
            params={"page": page, "page_size": VERIFY_PAGE_SIZE},
        )
        data = unwrap(response).get("data") or {}
        batch = data.get("items") or []
        documents.extend(batch)
        total = int(data.get("total") or 0)
        if not batch or len(documents) >= total:
            break
    return documents


def run_verify(plans: list[FilePlan], args: argparse.Namespace) -> int:
    """只读对账：本地文件 ↔ 后端文档（file_name 精确优先，标题唯一时兜底）。

    仅发 GET 请求，不上传、不删除、不重建切片。
    """
    print(f"[verify] 只读对账，不上传/不修改任何数据；API {args.api}")
    print(f"[verify] 本地语料文件 {len(plans)} 个")
    with httpx.Client(base_url=args.api.rstrip("/"), timeout=30.0) as client:
        try:
            health = unwrap(client.get("/api/v1/health"))
            token = login(client, args.email, args.password)
            documents = fetch_all_documents(client, token)
        except Exception as exc:
            print(f"[verify] 无法完成对账：{exc}")
            return 2
        print(f"[verify] health={health.get('status')}；后端文档 {len(documents)} 个")

    by_file: dict[str, dict] = {}
    by_title: dict[str, list[dict]] = {}
    for document in documents:
        by_file.setdefault(document.get("file_name") or "", document)
        by_title.setdefault(document.get("title") or "", []).append(document)

    local_names = {plan.path.name for plan in plans}
    counts = {"READY": 0, "FAILED": 0, "OTHER": 0, "MISSING": 0, "TITLE_ONLY": 0}
    print("| 序号 | 语料文件 | 后端文档标题 | 文档ID | 切片 | 状态 |")
    print("| --- | --- | --- | --- | --- | --- |")
    for index, plan in enumerate(plans, start=1):
        document = by_file.get(plan.path.name)
        note = ""
        if document is None:
            candidates = by_title.get(plan.title) or []
            if len(candidates) == 1:
                document, note = candidates[0], "（按标题兜底匹配）"
                counts["TITLE_ONLY"] += 1
        if document is None:
            counts["MISSING"] += 1
            print(f"| {index} | {plan.path.name} | - | - | - | 未入库 |")
            continue

        status = document.get("processing_status") or "UNKNOWN"
        status_key = status if status in ("READY", "FAILED") else "OTHER"
        counts[status_key] += 1
        doc_id = str(document.get("id") or "")
        print(
            f"| {index} | {plan.path.name} | {document.get('title') or '-'} "
            f"| {doc_id[:8]}{note} | {document.get('chunk_count', 0)} | {status} |"
        )

    orphans = [
        document
        for document in documents
        if (document.get("file_name") or "") not in local_names
    ]
    for document in orphans:
        print(
            f"[verify] 后端孤儿文档（本地无对应文件）：{document.get('file_name')} "
            f"| {document.get('title')} | {str(document.get('id') or '')[:8]} "
            f"| chunks={document.get('chunk_count', 0)} | {document.get('processing_status')}"
        )
    file_counts: dict[str, int] = {}
    for document in documents:
        name = document.get("file_name") or ""
        file_counts[name] = file_counts.get(name, 0) + 1
    duplicates = {name: count for name, count in file_counts.items() if count > 1}
    for name, count in duplicates.items():
        print(f"[verify] 后端同名重复文档：{name} × {count} 条（历史重复上传，本次未清理）")
    print(
        f"[verify] 汇总：READY={counts['READY']} FAILED={counts['FAILED']} "
        f"其他={counts['OTHER']} 未入库={counts['MISSING']} "
        f"文件名不一致(按标题兜底)={counts['TITLE_ONLY']} 后端孤儿={len(orphans)} "
        f"同名重复={len(duplicates)} 总计文件={len(plans)} 后端文档={len(documents)}"
    )
    return 0 if counts["MISSING"] == 0 and not orphans else 1


def main() -> int:
    args = parse_args()
    files_dir: Path = args.files_dir

    if not files_dir.is_dir():
        print(f"[ingest] 目录不存在：{files_dir}")
        return 2
    ledger_path = args.ledger or (files_dir.parent / "README.md")
    ledger = load_ledger(ledger_path)
    plans = build_plan(files_dir, ledger)

    if not plans:
        print(f"[ingest] {files_dir} 下没有可入库的 .md/.pdf/.docx/.txt 文件")
        return 0

    if args.verify:
        return run_verify(plans, args)

    print(
        f"[ingest] 待处理 {len(plans)} 个文件；台账 {ledger_path}（{len(ledger)} 条）"
        f"；API {args.api}"
    )
    for plan in plans:
        print(
            f"  - {plan.path.name}\n"
            f"      title={plan.title}\n"
            f"      category={plan.category_code} ({plan.category_source})\n"
            f"      publisher={PUBLISHER}\n"
            f"      source_url={plan.source_url}"
            + (f"\n      ledger={plan.ledger_name}" if plan.ledger_name else "")
        )

    if args.dry_run:
        print("[ingest] --dry-run：仅打印映射，未登录、未上传")
        return 0

    results: list[tuple[FilePlan, str, str]] = []
    with httpx.Client(base_url=args.api.rstrip("/"), timeout=30.0) as client:
        try:
            health = unwrap(client.get("/api/v1/health"))
        except Exception as exc:
            print(f"[ingest] 后端健康检查失败：{exc}")
            return 2
        print(f"[ingest] health={health.get('status')} db={health.get('db')} redis={health.get('redis')}")

        try:
            token = login(client, args.email, args.password)
            categories = list_categories(client, token)
        except Exception as exc:
            print(f"[ingest] 登录/分类查询失败：{exc}")
            return 2
        print(f"[ingest] 登录成功：{args.email}；分类 {len(categories)} 个")

        for plan in plans:
            category_id = categories.get(plan.category_code)
            if category_id is None:
                print(f"      ! 分类 {plan.category_code} 未就绪，文档将以未分类上传")
            if args.skip_existing:
                try:
                    if plan.title in existing_titles(client, token, plan.title):
                        print(f"[SKIP] {plan.path.name} 已存在 READY 文档，跳过")
                        results.append((plan, "SKIP", ""))
                        continue
                except Exception as exc:
                    print(f"      ! 查询既有文档失败，继续上传：{exc}")
            try:
                document_id = upload(client, token, plan, category_id)
            except Exception as exc:
                print(f"[FAILED] {plan.path.name} 上传失败：{exc}")
                results.append((plan, "UPLOAD_FAILED", str(exc)))
                continue

            document = poll_document(
                client,
                token,
                document_id,
                timeout=args.poll_timeout,
                interval=args.poll_interval,
            )
            status = document.get("processing_status", "UNKNOWN")
            detail = ""
            if status == "READY":
                detail = f"chunks={document.get('chunk_count', 0)}"
                print(f"[READY] {plan.path.name} id={document_id} {detail}")
            else:
                detail = (document.get("error_message") or "").strip()
                print(f"[{status}] {plan.path.name} id={document_id} error={detail}")
            results.append((plan, status, detail))

    ready = sum(1 for _, status, _ in results if status == "READY")
    skipped = sum(1 for _, status, _ in results if status == "SKIP")
    failed = len(results) - ready - skipped
    print(f"[ingest] 汇总：READY={ready} FAILED/其他={failed} SKIP={skipped} 总计={len(results)}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())