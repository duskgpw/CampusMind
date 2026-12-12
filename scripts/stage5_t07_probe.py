"""阶段 5 T-07 六场景 agent_run_logs 归档（容器内运行）。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import asyncpg
import httpx

BASE = "http://127.0.0.1:8000"
DSN = "postgresql://campusmind:campusmind@postgres:5432/campusmind"
OUT = Path("evidence/v1.1/t07_agent_run_logs.json")

SCENES = [
    ("S1", "student1@ynufe.edu.cn", "学校图书馆周几闭馆？", "CAMPUS_RAG", ["knowledge_agent"]),
    ("S2", "student1@ynufe.edu.cn", "帮我制定未来 7 天复习计划，并避开我的课表", "ACADEMIC|HYBRID", ["student_agent", "task_planning"]),
    ("S3", "student1@ynufe.edu.cn", "我宿舍水管漏水了，帮我报修", "CAMPUS_LIFE", ["student_agent", "business_execution"]),
    ("S4", "teacher1@ynufe.edu.cn", "帮我查微观经济学第 3 次作业还有哪些学生没交", "ACADEMIC|GENERAL", ["teacher_agent"]),
    ("S5", "student1@ynufe.edu.cn", "结合我上传的奖学金自述草稿，看我缺哪些材料", "HYBRID|GENERAL", ["knowledge_agent", "personal_assistant"]),
    ("S6", "student1@ynufe.edu.cn", "你好，还记得我每天复习 2 小时的偏好吗？", "GENERAL", ["personal_assistant"]),
]


def ask(client: httpx.Client, email: str, question: str) -> str:
    login = client.post("/api/v1/auth/login", json={"email": email, "password": "Demo@12345"})
    login.raise_for_status()
    headers = {"Authorization": f"Bearer {login.json()['data']['access_token']}"}
    conv = client.post("/api/v1/conversations", headers=headers, json={"title": "T07"})
    conv.raise_for_status()
    conv_id = conv.json()["data"]["id"]
    with client.stream(
        "POST",
        f"/api/v1/conversations/{conv_id}/messages",
        headers={**headers, "Accept": "text/event-stream"},
        json={"content": question, "stream": True},
    ) as resp:
        resp.raise_for_status()
        for _ in resp.iter_lines():
            pass
    return conv_id


async def latest_log(conn: asyncpg.Connection, conv_id: str) -> dict:
    row = await conn.fetchrow(
        "SELECT route_decision, agents_involved, status FROM agent_run_logs "
        "WHERE conversation_id = $1 ORDER BY created_at DESC LIMIT 1",
        conv_id,
    )
    if not row:
        return {}
    agents = row["agents_involved"]
    if isinstance(agents, str):
        try:
            agents = json.loads(agents)
        except json.JSONDecodeError:
            agents = []
    return {"route_decision": row["route_decision"], "agents_involved": agents, "status": row["status"]}


async def main() -> int:
    results = []
    conn = await asyncpg.connect(DSN)
    try:
        with httpx.Client(base_url=BASE, timeout=300) as client:
            for sid, email, question, expected_route, expected_agents in SCENES:
                conv_id = ask(client, email, question)
                await asyncio.sleep(1.0)
                log = await latest_log(conn, conv_id)
                route = log.get("route_decision", "")
                agents = log.get("agents_involved") or []
                route_ok = route in expected_route.split("|")
                agents_ok = set(expected_agents).issubset(set(agents))
                print(f"[{sid}] route={route} agents={agents} route_ok={route_ok} agents_ok={agents_ok}")
                results.append(
                    {
                        "scene": sid,
                        "question": question,
                        "conversation_id": conv_id,
                        "expected_route_in": expected_route.split("|"),
                        "expected_agents_subset": expected_agents,
                        "actual": log,
                        "route_ok": route_ok,
                        "agents_ok": agents_ok,
                        "pass": bool(route_ok and agents_ok),
                    }
                )
    finally:
        await conn.close()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    passed = sum(1 for r in results if r["pass"])
    print(f"T07 {passed}/{len(results)} PASS; out={OUT}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))