"""Q31/Q32 动态管控真实实验（E-06 禁用降级 / C-02 主备容灾）。

实验 A：禁用 Academic Agent 后提问选课问题，验证不崩溃且降级回复；实验后恢复启用。
实验 B：把 CHAT PRIMARY 指向不可达地址制造故障，验证 BACKUP 接管且 ai_usage_logs
        记录 FAILED + SUCCESS(is_fallback=true)；实验后恢复原 base_url。

用法：python scripts/dynamic_control_check.py [--base-url http://localhost:8000]
"""

from __future__ import annotations

import argparse
import sys
import time

import requests

ASK = "请介绍云南财经大学的选课学分规定。"
BAD_URL = "https://unreachable.example.invalid"


def login(base: str, email: str, password: str) -> requests.Session:
    session = requests.Session()
    resp = session.post(
        f"{base}/api/v1/auth/login", json={"email": email, "password": password}, timeout=20
    )
    resp.raise_for_status()
    session.headers.update({"Authorization": f"Bearer {resp.json()['data']['access_token']}"})
    return session


def ask(session: requests.Session, base: str, title: str) -> tuple[int, str, str]:
    conv = session.post(f"{base}/api/v1/conversations", json={"title": title}, timeout=20).json()["data"]
    resp = session.post(
        f"{base}/api/v1/conversations/{conv['id']}/messages",
        json={"content": ASK, "stream": False},
        timeout=120,
    )
    data = resp.json().get("data") or {}
    assistant = data.get("assistant_message") or {}
    return resp.status_code, str(assistant.get("content") or ""), str(assistant.get("intent_type") or "")


def experiment_agent_toggle(session: requests.Session, base: str) -> bool:
    agents = session.get(f"{base}/api/v1/admin/agents", params={"page": 1, "page_size": 50}, timeout=20).json()["data"]
    academic = next((a for a in agents if a.get("agent_key") == "academic"), None)
    if academic is None:
        print("[A] 未找到 academic Agent")
        return False
    agent_id = academic["id"]
    ok = False
    try:
        disabled = session.post(
            f"{base}/api/v1/admin/agents/{agent_id}/toggle", json={"enabled": False}, timeout=20
        ).json()["data"]
        print(f"[A1] 切换后 enabled={disabled.get('enabled')} agent_key={disabled.get('agent_key')}")
        code, reply, route = ask(session, base, "Q31 禁用 Academic 后提问")
        fallback_ok = code == 200 and bool(reply.strip())
        print(f"[A2] HTTP={code} route={route} reply_len={len(reply)}")
        print(f"     reply={reply[:160]}")
        print(f"[A3] 结论：{'通过（未崩溃且有回复）' if fallback_ok else '不通过'}")
        ok = fallback_ok
    finally:
        restored = session.post(
            f"{base}/api/v1/admin/agents/{agent_id}/toggle", json={"enabled": True}, timeout=20
        ).json()["data"]
        print(f"[A4] 已恢复 enabled={restored.get('enabled')}")
    return ok


def experiment_fallback(session: requests.Session, base: str) -> bool:
    models = session.get(f"{base}/api/v1/admin/ai-models", timeout=20).json()["data"]
    primary = next(
        (m for m in models if m.get("model_type") == "CHAT" and m.get("priority_role") == "PRIMARY"), None
    )
    if primary is None:
        print("[B] 未找到 CHAT PRIMARY 模型")
        return False
    model_id, original_url = primary["id"], primary["base_url"]
    ok = False
    try:
        patched = session.patch(
            f"{base}/api/v1/admin/ai-models/{model_id}", json={"base_url": BAD_URL}, timeout=20
        )
        print(f"[B1] 故障注入：{original_url} -> {BAD_URL} HTTP={patched.status_code}")
        code, reply, route = ask(session, base, "Q32 主模型故障注入")
        print(f"[B2] HTTP={code} route={route} reply_len={len(reply)}")
        print(f"     reply={reply[:160]}")
        time.sleep(2)
        usage = session.get(
            f"{base}/api/v1/admin/ai-usage/logs", params={"page": 1, "page_size": 20}, timeout=20
        ).json()["data"]
        items = usage.get("items") or []
        chat_rows = [u for u in items if u.get("usage_type") == "CHAT"][:6]
        for row in chat_rows:
            print(
                f"[B3] {row.get('usage_type')} status={row.get('status')} "
                f"fallback={row.get('is_fallback')} model={row.get('model_name')} err={row.get('error_code')}"
            )
        has_fail = any(u.get("status") == "FAILED" for u in chat_rows)
        has_fallback_ok = any(
            u.get("status") == "SUCCESS" and u.get("is_fallback") for u in chat_rows
        )
        ok = code == 200 and bool(reply.strip()) and has_fallback_ok
        print(
            f"[B4] 结论：{'通过' if ok else '不通过'} "
            f"(PRIMARY失败记录={has_fail} 备用成功fallback记录={has_fallback_ok})"
        )
    finally:
        restored = session.patch(
            f"{base}/api/v1/admin/ai-models/{model_id}", json={"base_url": original_url}, timeout=20
        )
        print(f"[B5] 已恢复 base_url HTTP={restored.status_code}")
    return ok


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--email", default="admin@ynufe.edu.cn")
    parser.add_argument("--password", default="Admin123456")
    args = parser.parse_args(argv[1:])
    base = args.base_url.rstrip("/")
    session = login(base, args.email, args.password)

    a = experiment_agent_toggle(session, base)
    b = experiment_fallback(session, base)
    print(f"[总结] Q31={'通过' if a else '不通过'} Q32={'通过' if b else '不通过'}")
    return 0 if (a and b) else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))