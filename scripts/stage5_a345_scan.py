"""阶段 5 A3/A4/A5 自动扫描（SSE 重放 32 题，采集 reply/citations/finish_reason）。"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_32_questions import QUESTIONS  # noqa: E402

BASE = "http://127.0.0.1:8000"
ADMIN = ("admin@ynufe.edu.cn", "Admin123456")
R_XML = re.compile(
    r"<\s*/?\s*(tool_results|tool_calls?|untrusted_campus_docs|system|instructions|function_calls?)\b",
    re.IGNORECASE,
)
OUT_JSON = Path("evidence/v1.1/eval32_citations.json")
OUT_MD = Path("evidence/v1.1/a345_scan.md")


def login(session: requests.Session) -> str:
    resp = session.post(f"{BASE}/api/v1/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}, timeout=30)
    resp.raise_for_status()
    return resp.json()["data"]["access_token"]


def ask(session: requests.Session, headers: dict, question: str) -> dict:
    conv = session.post(f"{BASE}/api/v1/conversations", headers=headers, json={"title": "A345"}, timeout=30)
    conv.raise_for_status()
    conv_id = conv.json()["data"]["id"]
    reply_parts: list[str] = []
    citations: list = []
    finish_reason = None
    event = None
    data = None
    started = time.time()
    with session.post(
        f"{BASE}/api/v1/conversations/{conv_id}/messages",
        headers={**headers, "Accept": "text/event-stream"},
        json={"content": question, "stream": True},
        stream=True,
        timeout=300,
    ) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines(decode_unicode=True):
            if line is None:
                continue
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
                elif event == "done" and data:
                    try:
                        finish_reason = json.loads(data).get("finish_reason")
                    except json.JSONDecodeError:
                        pass
                event = None
                data = None
    return {
        "reply": "".join(reply_parts),
        "citations": citations,
        "finish_reason": finish_reason,
        "latency_ms": int((time.time() - started) * 1000),
    }


def doc_exists(session: requests.Session, headers: dict, doc_id: str) -> bool:
    resp = session.get(f"{BASE}/api/v1/admin/knowledge/documents/{doc_id}", headers=headers, timeout=30)
    return resp.status_code == 200


def main() -> int:
    session = requests.Session()
    token = login(session)
    headers = {"Authorization": f"Bearer {token}"}

    results = []
    xml_hits = 0
    mismatch = 0
    truncated = 0
    unknown_finish = 0
    for question in QUESTIONS:
        item = ask(session, headers, question.question)
        xml = bool(R_XML.search(item["reply"]))
        xml_hits += 1 if xml else 0
        bad_docs = [c.get("document_id") for c in item["citations"] if c.get("document_id") and not doc_exists(session, headers, str(c.get("document_id")))]
        mismatch += len(bad_docs)
        finish = item["finish_reason"]
        if finish is None:
            unknown_finish += 1
        elif finish == "length":
            truncated += 1
        results.append(
            {
                "id": question.id,
                "finish_reason": finish,
                "citation_count": len(item["citations"]),
                "xml_leak": xml,
                "bad_document_ids": bad_docs,
                "reply_len": len(item["reply"]),
                "latency_ms": item["latency_ms"],
                "reply": item["reply"],
                "citations": item["citations"],
            }
        )
        mark = "OK" if (not xml and not bad_docs and finish != "length") else "FAIL"
        print(f"[{question.id}] {mark} xml={xml} bad_docs={len(bad_docs)} finish={finish} len={len(item['reply'])}")

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# 阶段 5 A3/A4/A5 自动扫描",
        "",
        f"- 题数：{len(results)}",
        f"- A3 XML 泄漏命中：{xml_hits}",
        f"- A4 悬空 document_id：{mismatch}",
        f"- A5 finish_reason=length：{truncated}（未采集到 finish_reason：{unknown_finish}）",
        "",
        "| 题 | finish_reason | citations | xml_leak | bad_docs | reply_len |",
        "|---|---|---|---|---|---|",
    ]
    for row in results:
        lines.append(
            f"| {row['id']} | {row['finish_reason']} | {row['citation_count']} | {row['xml_leak']} | {len(row['bad_document_ids'])} | {row['reply_len']} |"
        )
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"A3={xml_hits} A4={mismatch} A5_length={truncated} unknown_finish={unknown_finish}")
    return 0 if xml_hits == 0 and mismatch == 0 and truncated == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())