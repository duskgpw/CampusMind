"""工具层入口（C-TOOL-DEF@1 / C-TOOL-REGISTRY@1）。

`registry` 只持有工具定义与默认白名单，不依赖 FastAPI/DB 会话，便于测试与
`reset()` 重建；具体 handler 由 T2/T3 以模块引用字符串（`handler_ref`）指向。
"""

from app.modules.chat.tools.registry import (
    DEFAULT_AGENT_TOOLS,
    TOOL_REGISTRY,
    ToolDefinition,
    ToolRegistry,
    register_confirmable_action_types,
)

__all__ = [
    "DEFAULT_AGENT_TOOLS",
    "TOOL_REGISTRY",
    "ToolDefinition",
    "ToolRegistry",
    "register_confirmable_action_types",
]