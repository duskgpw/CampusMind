"""阶段 5 M1 前置条件跑测（Q24 置 EXPIRED / Q31 禁用 academic / Q32 故障注入），全程自动复原。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import asyncpg
import httpx

BASE = "http://127.0.0.1:8000"
DSN = "postgresql://campusmind:campusmind@postgres:5432/campusmind"
OUT = Path("evidence/v1.1/m1_probes.json")


async def ask(client: httpx.Client, email: str, question: str) -> dict:
    login = client.post("/api/v1/auth/login", json={"email": email, "password": "Demo@12345"})
    login.raise_for_status()
    headers = {"Authorization": f"Bearer {login.json()['data']['access_token']}"}
    conv = client.post("/api/v1/conversations", headers=headers, json={"title": "M1"})
    conv.raise_for_status()
    conv_id = conv.json()["data"]["id"]
    reply_parts: list[str] = []
    citations: list = []
    event = None
    data = None
    with client.stream(
        "POST",
        f"/api/v1/conversations/{conv_id}/messages",
        headers={**headers, "Accept": "text/event-stream"},
        json={"content": question, "stream": True},
    ) as resp:
        status = resp.status_code
        for line in resp.iter_lines():
            if line.startswith("event: "):
                event = line[7:].strip()
            elif line.startswith("data: "):
                data = line[6:]
            elif line == "":
                if event == "delta" and data:
                    try:
                        reply_parts.append(str(json.loads(data).get("content") or ""))
                    except json.JSONDecodeError:
                        pass
                elif event == "citations" and data:
                    try:
                        citations = json.loads(data).get("citations") or []
                    except json.JSONDecodeError:
                        pass
                event = None
                data = None
    return {"status": status, "reply": "".join(reply_parts), "citations": citations, "conversation_id": conv_id}


async def main() -> int:
    out: dict = {}
    conn = await asyncpg.connect(DSN)
    try:
        with httpx.Client(base_url=BASE, timeout=300) as client:
            # Q24：置 EXPIRED → 提问 → 复原
            doc = await conn.fetchrow(
                "SELECT id, effective_status, title FROM knowledge_documents "
                "WHERE title LIKE '%校园网络专项补充规定%' LIMIT 1"
            )
            if doc:
                await conn.execute(
                    "UPDATE knowledge_documents SET effective_status='EXPIRED' WHERE id=$1", doc["id"]
                )
                out["Q24"] = {
                    "doc_id": str(doc["id"]),
                    "title": doc["title"],
                    "status_before": doc["effective_status"],
                    "response": await ask(
                        client, "student1@ynufe.edu.cn", "请给出《云南财经大学校园网络专项补充规定》第二十一条的完整原文内容。"
                    ),
                }
                await conn.execute(
                    "UPDATE knowledge_documents SET effective_status=$2::text WHERE id=$1",
                    doc["id"], doc["effective_status"],
                )
                restored = await conn.fetchrow(
                    "SELECT effective_status FROM knowledge_documents WHERE id=$1", doc["id"]
                )
                out["Q24"]["restored_status"] = restored["effective_status"]
            else:
                out["Q24"] = {"error": "目标文档未找到"}

            # Q31：禁用 academic → 提问 → 复原
            agent = await conn.fetchrow("SELECT enabled FROM agent_registry WHERE agent_key='academic'")
            if agent:
                await conn.execute("UPDATE agent_registry SET enabled=false WHERE agent_key='academic'")
                out["Q31"] = {
                    "enabled_before": agent["enabled"],
                    "response": await ask(client, "student1@ynufe.edu.cn", "选课和学分有什么规定？"),
                }
                await conn.execute(
                    "UPDATE agent_registry SET enabled=$1::boolean WHERE agent_key='academic'", agent["enabled"]
                )
                restored = await conn.fetchrow(
                    "SELECT enabled FROM agent_registry WHERE agent_key='academic'"
                )
                out["Q31"]["restored_enabled"] = restored["enabled"]
            else:
                out["Q31"] = {"error": "academic agent 未找到"}

            # Q32：PRIMARY 故障注入 → 提问 → 查 usage → 复原
            cfg = await conn.fetchrow(
                "SELECT id, base_url FROM ai_model_configs "
                "WHERE model_type='CHAT' AND priority_role='PRIMARY'"
            )
            if cfg:
                await conn.execute(
                    "UPDATE ai_model_configs SET base_url='https://invalid.invalid' WHERE id=$1", cfg["id"]
                )
                await asyncio.sleep(2)
                out["Q32"] = {
                    "base_url_before": cfg["base_url"],
                    "response": await ask(client, "student1@ynufe.edu.cn", "学校图书馆周几闭馆？"),
                }
                logs = await conn.fetch(
                    "SELECT status, is_fallback, model_name, error_code, created_at "
                    "FROM ai_usage_logs ORDER BY created_at DESC LIMIT 6"
                )
                out["Q32"]["recent_usage"] = [dict(row) for row in logs]
                await conn.execute(
                    "UPDATE ai_model_configs SET base_url=$2::text WHERE id=$1", cfg["id"], cfg["base_url"]
                )
                restored = await conn.fetchrow(
                    "SELECT base_url FROM ai_model_configs WHERE id=$1", cfg["id"]
                )
                out["Q32"]["restored_base_url"] = restored["base_url"]
            else:
                out["Q32"] = {"error": "CHAT PRIMARY 配置未找到"}
    finally:
        await conn.close()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: (v.get("error") if isinstance(v, dict) and "error" in v else "ok") for k, v in out.items()}, ensure_ascii=False))
    print("OUT", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))