"""chat 模块：会话 CRUD、Hybrid 意图路由、AgentSkill 体系与五类 SSE 事件帧对话接口（T10）。

router 由 T11 按 C-ROUTER-WIRING@1 装配（prefix=/api/v1/conversations）；
本包 import 无副作用（不连数据库/Redis），保证装配安全。
"""