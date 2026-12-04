#!/usr/bin/env python3
"""CampusMind E2E 三态验证客户端：登录 -> 建会话 -> 分别以三模式发消息，打印真实 SSE 帧。

在 campusmind_default 网络内运行，直接访问 api 容器（默认 http://campusmind-e2e-api:8000）：
  docker run --rm --network campusmind_default -v D:\\CampusMind\\scripts:/scripts \
    campusmind-api:latest python /scripts/verify_e2e_states.py

用于自检环境是否可触发三态；不修改任何业务代码。
"""

from __future__ import annotations

import json
import os

import httpx

BASE = os.environ.get("E2E_API_BASE", "http://campusmind-e2e-api:8000")
EMAIL = os.environ.get("DEMO_EMAIL", "demo@ynufe.edu.cn")
PASSWORD = os.environ.get("DEMO_PASSWORD", "Demo123456")

CASES = [
    ("normal", "演示正常完成 [[mode:normal]]"),
    ("fail", "演示显式错误帧 [[mode:fail]]"),
    ("error", "演示上游提前关闭 [[mode:error]]"),
]


def main() -> int:
    with httpx.Client(base_url=BASE, timeout=90.0) as client:
        login = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
        print("[verify] login", login.status_code, login.json().get("code"))
        login.raise_for_status()
        token = login.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        conv = client.post(
            "/api/v1/conversations", json={"title": "verify-三态"}, headers=headers
        )
        conv.raise_for_status()
        conv_id = conv.json()["data"]["id"]
        print("[verify] conversation", conv_id)

        for label, message in CASES:
            print(f"\n===== CASE {label} =====")
            events: list[str] = []
            with client.stream(
                "POST",
                f"/api/v1/conversations/{conv_id}/messages",
                json={"content": message, "stream": True},
                headers=headers,
            ) as resp:
                print("[verify] http", resp.status_code, resp.headers.get("content-type"))
                for line in resp.iter_lines():
                    if not line:
                        continue
                    events.append(line)
                    if len(events) >= 60:
                        break
            for line in events:
                print("   ", line[:200])
            summary = [e for e in events if e.startswith("event:")]
            print("[verify] events:", summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())