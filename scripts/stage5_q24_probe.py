"""阶段 5 Q24（H-06）：临时上传《校园网络专项补充规定》→ 命中验证 → 置 EXPIRED → 停用验证 → 删除。"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import asyncpg
import httpx

BASE = "http://127.0.0.1:8000"
DSN = "postgresql://campusmind:campusmind@postgres:5432/campusmind"
OUT = Path("evidence/v1.1/m1_probes.json")
TITLE = "云南财经大学校园网络专项补充规定（临时验收件）"
CONTENT = """# 云南财经大学校园网络专项补充规定（临时验收件）

第二十一条 校园网临时账号由信息化中心审批，单次有效期不超过七日，逾期自动失效。
第二十二条 本补充规定仅用于验收测试，正式发布以学校官网版本为准。
"""


def login(client: httpx.Client, email: str, password: str) -> dict:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    resp.raise_for_status()
    return {"Authorization": f"Bearer {resp.json()['data']['access_token']}"}


def ask(client: httpx.Client, headers: dict, question: str) -> dict:
    conv = client.post("/api/v1/conversations", headers=headers, json={"title": "Q24"})
    conv.raise_for_status()
    conv_id = conv.json()["data"]["id"]
    reply: list[str] = []
    citations: list = []
    event = None
    data = None
    with client.stream(
        "POST",
        f"/api/v1/conversations/{conv_id}/messages",
        headers={**headers, "Accept": "text/event-stream"},
        json={"content": question, "stream": True},
    ) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if line.startswith("event: "):
                event = line[7:].strip()
            elif line.startswith("data: "):
                data = line[6:]
            elif line == "":
                if event == "delta" and data:
                    try:
                        reply.append(str(json.loads(data).get("content") or ""))
                    except json.JSONDecodeError:
                        pass
                elif event == "citations" and data:
                    try:
                        citations = json.loads(data).get("citations") or []
                    except json.JSONDecodeError:
                        pass
                event = None
                data = None
    return {"reply": "".join(reply), "citations": citations}


async def main() -> int:
    result: dict = {}
    conn = await asyncpg.connect(DSN)
    try:
        with httpx.Client(base_url=BASE, timeout=300) as client:
            admin_headers = login(client, "admin@ynufe.edu.cn", "Admin123456")
            student_headers = login(client, "student1@ynufe.edu.cn", "Demo@12345")

            upload = client.post(
                "/api/v1/admin/knowledge/documents",
                headers=admin_headers,
                files={"file": (f"{TITLE}.md", CONTENT.encode("utf-8"), "text/markdown")},
                data={"title": TITLE, "effective_status": "ACTIVE"},
            )
            result["upload_status"] = upload.status_code
            upload.raise_for_status()
            doc_id = (upload.json().get("data") or {}).get("id") or upload.json().get("data", {}).get("document_id")
            result["doc_id"] = str(doc_id)

            # 轮询 processing_status 至 ready（直接查 DB，避免列表分页/字段差异）
            ready = False
            deadline = time.time() + 240
            last_status = None
            chunk_count = 0
            while time.time() < deadline:
                row = await conn.fetchrow(
                    "SELECT processing_status, chunk_count FROM knowledge_documents WHERE id=$1::uuid",
                    doc_id,
                )
                if row:
                    last_status = row["processing_status"]
                    chunk_count = row["chunk_count"] or 0
                    if str(last_status).lower() == "ready":
                        ready = True
                        break
                await asyncio.sleep(3)
            result["processing_status"] = last_status
            result["chunk_count"] = chunk_count
            result["ready"] = ready
            if not ready:
                result["error"] = "文档未在 240s 内 ready（ARQ/嵌入未完成）"

            if ready:
                hit = ask(client, student_headers, "《云南财经大学校园网络专项补充规定》第二十一条是怎么规定的？")
                hit_docs = [str(c.get("document_id")) for c in hit.get("citations") or []]
                result["hit_before_expire"] = {
                    "reply_len": len(hit.get("reply") or ""),
                    "citation_docs": hit_docs,
                    "doc_cited": str(doc_id) in hit_docs,
                }

                await conn.execute(
                    "UPDATE knowledge_documents SET effective_status='EXPIRED' WHERE id=$1::uuid", doc_id
                )
                await asyncio.sleep(2)
                miss = ask(client, student_headers, "《云南财经大学校园网络专项补充规定》第二十一条是怎么规定的？")
                miss_docs = [str(c.get("document_id")) for c in miss.get("citations") or []]
                result["after_expire"] = {
                    "reply_len": len(miss.get("reply") or ""),
                    "citation_docs": miss_docs,
                    "doc_cited": str(doc_id) in miss_docs,
                    "reply_excerpt": (miss.get("reply") or "")[:200],
                }

            delete = client.delete(f"/api/v1/admin/knowledge/documents/{doc_id}", headers=admin_headers)
            result["delete_status"] = delete.status_code

            rows = await conn.fetch(
                "SELECT id, title, effective_status FROM knowledge_documents WHERE id=$1::uuid", doc_id
            )
            result["db_after_delete"] = [dict(r) for r in rows]
    finally:
        await conn.close()

    existing = {}
    if OUT.exists():
        try:
            existing = json.loads(OUT.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = {}
    existing["Q24"] = result
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(existing, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"ready": result.get("ready"), "hit": result.get("hit_before_expire"), "miss": result.get("after_expire"), "delete": result.get("delete_status")}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))