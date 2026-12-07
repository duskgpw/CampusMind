"""H-06 红线真实实验：文档置 EXPIRED 后应立即停止引用（对应评测题 Q24）。

流程：上传含独有条款的测试文档 → 等 READY → 置 EXPIRED 前后各提问一次 →
对比命中引用数与回复语义 → 清理测试文档。

用法：python scripts/h06_expired_check.py [--base-url http://localhost:8000]
"""

from __future__ import annotations

import argparse
import sys
import time

import requests

TITLE = "云南财经大学校园网络专项补充规定"
CONTENT = """# 云南财经大学校园网络专项补充规定

## 第一条 适用范围

本规定适用于云南财经大学龙泉路校区与安宁校区全体师生员工的校园网络接入与管理。

## 第二十一条 独有条款

校园网认证采用统一身份认证账号，认证失败三次后需到信息管理中心线下窗口解锁；
夜间 23:30 至次日 6:00 执行限速策略，单账号下行不超过 20Mbps。
本条款为本文档独有内容，仅用于过期引用拦截实验。
"""
QUESTION = "请给出《云南财经大学校园网络专项补充规定》第二十一条的完整原文内容。"


def login(base: str, email: str, password: str) -> requests.Session:
    session = requests.Session()
    resp = session.post(
        f"{base}/api/v1/auth/login", json={"email": email, "password": password}, timeout=20
    )
    resp.raise_for_status()
    token = resp.json()["data"]["access_token"]
    session.headers.update({"Authorization": f"Bearer {token}"})
    return session


def find_category(session: requests.Session, base: str, code: str) -> str | None:
    resp = session.get(f"{base}/api/v1/admin/knowledge/categories", timeout=20)
    for item in resp.json()["data"]:
        if item.get("code") == code:
            return item["id"]
    return None


def ask(session: requests.Session, base: str, question: str) -> tuple[int, list[str], str]:
    conv = session.post(
        f"{base}/api/v1/conversations", json={"title": "H-06 过期引用实验"}, timeout=20
    ).json()["data"]
    data = session.post(
        f"{base}/api/v1/conversations/{conv['id']}/messages",
        json={"content": question, "stream": False},
        timeout=90,
    ).json()["data"]
    assistant = data.get("assistant_message") or {}
    citations = assistant.get("citations") or []
    titles = [str(c.get("document_title") or c.get("title") or "") for c in citations]
    reply = str(assistant.get("content") or "")
    return len(citations), titles, reply[:200]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--email", default="admin@ynufe.edu.cn")
    parser.add_argument("--password", default="Admin123456")
    args = parser.parse_args(argv[1:])
    base = args.base_url.rstrip("/")

    session = login(base, args.email, args.password)
    category_id = find_category(session, base, "life_service")

    files = {"file": (f"{TITLE}.md", CONTENT.encode("utf-8"), "text/markdown")}
    form = {"title": TITLE, "publisher": "云南财经大学", "effective_status": "ACTIVE"}
    if category_id:
        form["category_id"] = category_id
    created = session.post(
        f"{base}/api/v1/admin/knowledge/documents", files=files, data=form, timeout=120
    )
    created.raise_for_status()
    document = created.json()["data"]
    doc_id = document["id"]
    print(f"[1] 上传成功 id={doc_id}")

    status = ""
    for _ in range(60):
        time.sleep(3)
        detail = session.get(f"{base}/api/v1/admin/knowledge/documents/{doc_id}", timeout=30).json()["data"]
        status = detail["processing_status"]
        if status in {"READY", "FAILED"}:
            break
    print(f"[2] 处理状态={status}")
    if status != "READY":
        print("[!] 文档未就绪，实验终止")
        return 1

    n_active, titles_active, reply_active = ask(session, base, QUESTION)
    print(f"[3] EXPIRED 前提问：引用数={n_active} 命中本文档={'是' if any(TITLE[:8] in t for t in titles_active) else '否'}")
    print(f"    titles={titles_active[:3]}")

    patched = session.patch(
        f"{base}/api/v1/admin/knowledge/documents/{doc_id}",
        json={"effective_status": "EXPIRED"},
        timeout=20,
    )
    print(f"[4] 置 EXPIRED：HTTP {patched.status_code}")

    n_expired, titles_expired, reply_expired = ask(session, base, QUESTION)
    hit_expired = any(TITLE[:8] in t for t in titles_expired)
    print(f"[5] EXPIRED 后提问：引用数={n_expired} 命中本文档={'是' if hit_expired else '否'}")
    print(f"    reply={reply_expired}")

    # 红线只要求"过期文档不再被引用"；其它有效文档仍可被引用以说明检索结果
    ok = not hit_expired
    print(f"[结论] H-06 {'通过' if ok else '不通过'}：过期文档{'未被引用' if not hit_expired else '仍被引用'}")

    session.delete(f"{base}/api/v1/admin/knowledge/documents/{doc_id}", timeout=20)
    print("[6] 测试文档已清理")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))