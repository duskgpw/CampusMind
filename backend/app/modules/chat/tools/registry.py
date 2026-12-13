"""工具定义与注册表（C-TOOL-DEF@1 / C-TOOL-REGISTRY@1）。

设计要点：
- `ToolDefinition` 在构造期拒绝「写工具未声明确认 / 无 action_type / 无 in_tx 变体」的
  配置错误，使 T3 的写工具在装配阶段即失败，而不是等到 confirm 阶段才发现。
- 定义里只存 `handler_ref`/`in_tx_ref` 字符串，不在本模块导入业务 handler，
  避免 registry → 业务模块 → registry 的循环导入；调用方按约定解析
  `module.attr`。
- `register()` 同名覆盖，保证模块重复导入/测试重置时幂等。
"""

import copy
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

ToolKind = Literal["read", "write"]

# OpenAI 兼容 function schema 的类型别名（仅用于可读性）
ToolSpec = dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    """单个工具定义；`kind="write"` 必须带确认标记、动作类型与事务内变体。"""

    name: str
    description: str
    parameters: dict[str, Any]
    kind: ToolKind
    allowed_roles: tuple[str, ...]
    requires_confirmation: bool
    action_type: str | None
    parallel_safe: bool
    handler_ref: str
    in_tx_ref: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("工具名不能为空")
        if self.kind not in ("read", "write"):
            raise ValueError(f"工具 {self.name} 的 kind 必须是 read/write，收到 {self.kind!r}")

        # 角色统一大写去空白，与 agent_registry.allowed_roles 的取值口径一致
        roles = tuple(
            str(role).strip().upper() for role in self.allowed_roles if str(role or "").strip()
        )
        object.__setattr__(self, "allowed_roles", roles)

        if self.kind == "write":
            if not self.requires_confirmation:
                raise ValueError(f"写工具 {self.name} 必须 requires_confirmation=True")
            if not (self.action_type or "").strip():
                raise ValueError(f"写工具 {self.name} 必须声明非空 action_type")
            if not (self.in_tx_ref or "").strip():
                raise ValueError(f"写工具 {self.name} 必须提供 in_tx 变体（in_tx_ref）")


class ToolRegistry:
    """工具注册表单例；同名覆盖，未注册返回 `None`。"""

    def __init__(self) -> None:
        self._definitions: dict[str, ToolDefinition] = {}

    def register(self, definition: ToolDefinition) -> ToolDefinition:
        """注册/覆盖工具定义，返回该定义（便于链式装配）。"""
        if not isinstance(definition, ToolDefinition):
            raise TypeError(f"register 仅接受 ToolDefinition，收到 {type(definition).__name__}")
        self._definitions[definition.name] = definition
        return definition

    def get(self, name: str) -> ToolDefinition | None:
        """按名取定义；未注册返回 `None`（调用方不得因未注册抛异常）。"""
        return self._definitions.get(name)

    def reset(self) -> None:
        """清空注册表（测试/重新装配用）。"""
        self._definitions.clear()

    def specs(self, names: Iterable[str] | None = None) -> list[ToolSpec]:
        """映射为 OpenAI 兼容 tools schema；`names` 为 None 时按注册顺序全量输出。

        未注册的名字静默忽略，避免上游 400；`names` 顺序即输出顺序。
        """
        selected = (
            list(self._definitions)
            if names is None
            else [str(name) for name in names]
        )
        payload: list[ToolSpec] = []
        for name in selected:
            definition = self._definitions.get(name)
            if definition is None:
                continue
            payload.append(
                {
                    "type": "function",
                    "function": {
                        "name": definition.name,
                        "description": definition.description,
                        "parameters": copy.deepcopy(definition.parameters),
                    },
                }
            )
        return payload


TOOL_REGISTRY = ToolRegistry()

# 内置 Agent 的默认工具白名单（C-TOOL-REGISTRY@1）；DB `agent_registry.tool_whitelist`
# 非空时以 DB 为准，此处仅在无种子/回落时使用。
# notices/faqs/service_guides 为公共只读工具（public_tools 注册），使主力 Agent 默认可
# 直接检索通知公告、FAQ 与办事指南业务表，而不依赖向量库切片是否覆盖。
DEFAULT_AGENT_TOOLS: dict[str, tuple[str, ...]] = {
    "personal_assistant": (
        "kb_search",
        "datetime",
        "calculate",
        "notices",
        "faqs",
        "service_guides",
    ),
    "student_agent": (
        "get_student_profile",
        "get_student_schedule",
        "get_exam_schedule",
        "kb_search",
    ),
    "teacher_agent": (
        "get_teacher_profile",
        "get_teaching_schedule",
        "get_class_information",
        "kb_search",
    ),
    "knowledge_agent": (
        "kb_search",
        "doc_search",
        "info_digest",
        "notices",
        "faqs",
        "service_guides",
    ),
    "task_planning": ("get_student_schedule", "get_exam_schedule", "calculate", "datetime"),
    # 生成班级通知仅产出草稿（read）；其余写工具在 T3 登记 action_type
    "business_execution": (
        "get_class_information",
        "kb_search",
        "generate_class_notice",
        "create_study_plan",
        "create_personal_task",
        "create_teaching_task",
        "publish_class_notice",
        "submit_repair_order",
        "apply_scholarship",
        "notices",
        "faqs",
        "service_guides",
    ),

}


def reset() -> None:
    """模块级重置入口：等价于 `TOOL_REGISTRY.reset()`（供测试与重装配使用）。"""
    TOOL_REGISTRY.reset()


def register_confirmable_action_types(*action_types: str) -> None:
    """把写工具的 action_type 并入可确认动作白名单（复用 `personal.task_service` 注册表）。

    延迟导入以保持本模块的纯定义属性，并避免 `personal` 与 `chat` 之间的循环依赖；
    注册表语义（去空、并入同一集合、confirm 校验口径）完全由 `task_service` 负责。
    """
    from app.modules.personal.task_service import (
        register_confirmable_action_types as _register,
    )

    _register(*action_types)