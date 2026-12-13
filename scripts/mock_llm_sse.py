#!/usr/bin/env python3
"""CampusMind E2E · OpenAI 兼容 Mock LLM/Embedding 服务（纯标准库，无需第三方依赖）。

用途：为「对话页三态」证据（正常完成 / 显式错误帧 / 上游提前无终态关闭）提供可控上游。

三种模式（由请求的 model 名称 或 最后一条 user 消息中的标记决定）：
  - normal : SSE 增量若干帧后 `data: [DONE]`（非流式则返回标准 JSON completion）
  - error  : 流式 -> 先发一帧 delta，随后直接断开连接（无 [DONE]、无 finish_reason）；
             非流式 -> HTTP 503（让意图路由快速失败并回退 GENERAL）
  - fail   : 立即 HTTP 503（流式/非流式皆是，触发主备全失败 -> 显式 error 帧）

模式判定优先级：消息标记 [[mode:fail|error|normal]] > model 名称含 fail/error > 默认 normal。

端点：
  POST /v1/chat/completions
  POST /v1/embeddings
  GET  /health

运行：python mock_llm_sse.py --host 0.0.0.0 --port 8790
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EMB_DIM = 1024
# 单请求体上限 1MB：防止无鉴权服务被超大 Content-Length 拖垮内存/线程
MAX_BODY_BYTES = 1024 * 1024


def decide_mode(model: str, last_user: str) -> str:
    text = (last_user or "").lower()
    if "[[mode:fail]]" in text:
        return "fail"
    if "[[mode:error]]" in text:
        return "error"
    if "[[mode:normal]]" in text:
        return "normal"
    name = (model or "").lower()
    if "fail" in name:
        return "fail"
    if "error" in name:
        return "error"
    return "normal"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 输出到 stderr，便于 docker logs 查看
        sys.stderr.write("[mock] " + (fmt % args) + "\n")
        sys.stderr.flush()

    def _read_json(self) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY_BYTES:
            self._send_json(
                413,
                {"error": {"message": "request body too large", "type": "invalid_request_error"}},
            )
            return None
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw or b"{}")
        except Exception:
            return {}

    def _send_json(self, status: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(body)
            self.wfile.flush()
        except Exception:
            pass

    def _start_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def _write_sse(self, payload: dict) -> None:
        line = "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"
        self.wfile.write(line.encode("utf-8"))
        self.wfile.flush()

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0].rstrip("/")
        if path in ("", "/health", "/v1/health"):
            self._send_json(200, {"status": "ok", "service": "mock-llm-sse"})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        body = self._read_json()
        if body is None:
            return
        path = self.path.split("?")[0].rstrip("/")
        model = str(body.get("model") or "")
        stream = bool(body.get("stream", False))
        messages = body.get("messages") or []
        last_user = ""
        for msg in messages:
            if isinstance(msg, dict) and msg.get("role") == "user":
                last_user = str(msg.get("content") or "")

        if path.endswith("/embeddings"):
            inputs = body.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            data = [
                {"object": "embedding", "index": i, "embedding": [0.01] * EMB_DIM}
                for i in range(len(inputs))
            ]
            self._send_json(
                200,
                {
                    "object": "list",
                    "data": data,
                    "model": model,
                    "usage": {"prompt_tokens": len(inputs)},
                },
            )
            return

        if not path.endswith("/chat/completions"):
            self._send_json(404, {"error": "not found"})
            return

        mode = decide_mode(model, last_user)
        sys.stderr.write(
            f"[mock] chat model={model!r} stream={stream} mode={mode} "
            f"last_user={last_user[:48]!r}\n"
        )
        sys.stderr.flush()

        if mode == "fail":
            self._send_json(
                503, {"error": {"message": "mock-fail: 503", "type": "server_error"}}
            )
            return

        if mode == "error":
            if not stream:
                self._send_json(
                    503,
                    {"error": {"message": "mock-error: 503(non-stream)", "type": "server_error"}},
                )
                return
            # 发一帧 delta 后立即断链：无 [DONE]、无 finish_reason（模拟上游提前无终态关闭）
            self._start_sse()
            self._write_sse(
                {
                    "object": "chat.completion.chunk",
                    "choices": [
                        {"index": 0, "delta": {"content": "这是即将被中断的部分回答：云南财经大学"}, "finish_reason": None}
                    ],
                }
            )
            time.sleep(3.0)
            try:
                self.connection.close()
            except Exception:
                pass
            return

        # normal
        if not stream:
            self._send_json(
                200,
                {
                    "id": "mock-normal-1",
                    "object": "chat.completion",
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "我是 CampusMind 演示助手（normal）。"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 12, "total_tokens": 22},
                },
            )
            return
        self._start_sse()
        for piece in ["你好，这是 ", "CampusMind 演示助手在 ", "【normal 模式】下的完整回答。"]:
            self._write_sse(
                {
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
                }
            )
            time.sleep(0.15)
        self._write_sse(
            {
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 12, "total_tokens": 22},
            }
        )
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        try:
            self.connection.close()
        except Exception:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="CampusMind mock LLM SSE server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    sys.stderr.write(f"[mock] listening on {args.host}:{args.port}\n")
    sys.stderr.flush()
    server.serve_forever()


if __name__ == "__main__":
    main()