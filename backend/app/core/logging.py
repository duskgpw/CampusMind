"""JSON 结构化日志与敏感字段脱敏（T1）。

- 全部日志以单行 JSON 输出到 stdout，便于容器采集与按 request_id 检索；
- request_id 由 main.py 的 X-Request-ID 中间件经 contextvars 自动关联到每条日志；
- SensitiveDataFilter 在格式化前对整条消息文本（含 %s 延迟格式化的 args）做敏感值掩码。
"""

import contextvars
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)

_MASK = "****"

# JSON 形态："password": "xxx"
_SENSITIVE_JSON_RE = re.compile(
    r'("(?:password|passwd|secret|token|api_key|api-key|apikey|authorization|access_token)"'
    r'\s*:\s*")([^"]*)(")',
    re.IGNORECASE,
)
# KV 形态：password=xxx / token: xxx / Authorization: Bearer xxx
_SENSITIVE_KV_RE = re.compile(
    r'((?:password|passwd|secret|token|api_key|api-key|apikey|authorization|access_token)'
    r'\s*[=:]\s*)((?:bearer\s+)?[^\s,;&"\']+|"[^"]*"|\'[^\']*\')',
    re.IGNORECASE,
)

_RESERVED_ATTRS = frozenset({
    "args", "asctime", "created", "exc_info", "exc_text", "filename", "funcName",
    "levelname", "levelno", "lineno", "module", "msecs", "message", "msg", "name",
    "pathname", "process", "processName", "relativeCreated", "stack_info",
    "thread", "threadName", "taskName",
})


def mask_sensitive(text_value: str) -> str:
    masked = _SENSITIVE_JSON_RE.sub(r"\g<1>" + _MASK + r"\g<3>", text_value)
    masked = _SENSITIVE_KV_RE.sub(r"\g<1>" + _MASK, masked)
    return masked


class SensitiveDataFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        masked = mask_sensitive(message)
        if masked != message:
            record.msg = masked
            record.args = None
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "request_id", None) or request_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        if record.exc_info:
            payload["exception"] = mask_sensitive(self.formatException(record.exc_info))
        for key, value in record.__dict__.items():
            if key not in _RESERVED_ATTRS and key != "request_id":
                payload[key] = value
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(env: str = "dev") -> None:
    level = logging.INFO if env == "prod" else logging.DEBUG
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SensitiveDataFilter())
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers = [handler]
    # uvicorn 默认 handler 输出非 JSON 文本，清空后统一经 root 走 JSON 格式与脱敏
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True