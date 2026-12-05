# 阶段 6 五类业务 Agent 系统与 Agent 管理后台开发计划（Diff-First · V1.0）

- 版本：V1.0（2026-12-05）｜编制：主控 Agent｜范围：CM-AI-005 / CM-ADMIN-001 / CM-ADMIN-002（module-04）
- 基线：当前 HEAD `6447eb0`（阶段 5 代码已冻结提交；阶段 5「未验收」仅差真实模型/Embedding 受控联调——外部凭据依赖，不阻塞本阶段编码）
- 冻结依据：`docs/architecture/03_Agent与RAG架构.md`、`docs/database/01_数据库设计.md` §3.17/§3.18、`docs/API/01_API接口规范.md` §8、`agent-workspace/api-contract.md`
- 路线：Diff-First（先对照冻结契约、再按差异增量实现）；**不重写**既有对话/RAG/网关。

## 一、现状 vs 冻结契约差异清单

| # | 冻结要求 | 现有实现 | 差异/动作 |
|---|---|---|---|
| D-06-01 | Agent 注册/发现由 `agent_registry` 表驱动（启停用/提示词/意图/工具白名单） | `skills/base.py` 内存 `SkillRegistry`（硬编码 4 skill：campus_rag/hybrid/general 等） | 新增 `chat/agents/registry.py`：DB 驱动加载 + 意图解析 + 缓存；保留内存注册为内置映射 |
| D-06-02 | 五类业务 Agent：Master + Campus QA / Academic / Campus Life / Service | 缺 academic/campus_life/service 三个 Skill（仅 campus_rag/hybrid/general） | 新增 `skills/{academic,campus_life,service}.py`（按知识分类过滤检索） |
| D-06-03 | Master 调度：任务规划、单/顺序/并行执行（并行 ≤2）、结果整合、质量检查 | service 直接 `resolve(intent)` 单 skill，无编排层 | 新增 `chat/agents/orchestrator.py`（调度 + 整合 + 有限自主参数） |
| D-06-04 | 执行轨迹写 `agent_run_logs`（task_id/route/agents_involved/execution_mode/duration/status/result_summary≤500/error_code） | 未落库 | orchestrator 内单事务写入（不阻断回答） |
| D-06-05 | Agent 管理 API 8 端点（§8：GET/POST/PATCH/DELETE /admin/agents、toggle、test、{id}/logs、agent-runs） | 无 | 新增 `chat/agents/admin_agents_router.py` + schemas；main.py 装配 |
| D-06-06 | 管理后台 Agent 管理页（列表/创建/配置/启停/调用情况/运行日志） | 无 AdminAgentsPage | 新增前端页 + 导航 + 路由 |
| D-06-07 | 对话 SSE 可选字段：meta.stage/agents、done.agents_involved（向后兼容） | service 未填充 agents | service 增量填充（五帧结构不变） |
| D-06-08 | 有限自主：MAX_AGENT_ROUNDS=3 / AGENT_TIMEOUT=20s / TASK_TIMEOUT=30s / MAX_TOOL_CALLS=3 / MAX_PARALLEL=2 | 无 | orchestrator 常量 + 超时控制 |

## 二、任务拆分（module-04）

| 任务 | 分支 | 写集 | 依赖 |
|---|---|---|---|
| S6-A | 后端 AI·Agent 调度与日志 | `chat/agents/{registry,orchestrator}.py`（新）、`chat/skills/{academic,campus_life,service}.py`（新）、`chat/skills/__init__.py`、`chat/service.py`（增量）、`chat/intent_router.py`（如缺意图映射）、`tests/test_agents.py`（新） | 基线 |
| S6-B | 后端·Agent 管理 API 与装配 | `chat/agents/{admin_agents_router,admin_schemas}.py`（新）、`main.py`（装配，唯一 owner）、`tests/test_agents_admin.py`（新） | S6-A 的 registry 契约（冻结，可并行） |
| S6-C | 前端·Agent 管理页与对话展示 | `pages/admin/AdminAgentsPage.tsx`（新）、`api/adminAgents.ts`（新）、`components/layout/AdminLayout.tsx`、`App.tsx`、`pages/workspace/ChatPage.tsx`（小改） | S6-B 接口契约（§8 冻结） |
| S6-D | 测试部署·五案例 + 收口 | `tests/test_agents_cases.py`（新）、`evidence/08-testing-reports/` | S6-A/B/C |

**并行度**：S6-A / S6-B / S6-C 写集互斥，可并行启动（S6-B/C 按已冻结 §8 契约与 registry 接口契约实现，不等待 A 完成）；S6-D 在三者完成后执行。

## 三、跨任务接口契约（派单前冻结）

### C-AGENT-REGISTRY@1（S6-A 提供，S6-B/编排消费）
```python
# chat/agents/registry.py
class AgentRegistryService:
    def __init__(self, session, tenant_id: str): ...
    async def list_enabled(self) -> list[AgentRegistry]      # enabled=true 按 sort_order
    async def resolve(self, intent_type: str) -> list[AgentRegistry]  # 支持的 agent（Master 不在内）
    async def get_by_key(self, agent_key: str) -> AgentRegistry | None
    async def invalidate_cache(self) -> None                  # 管理端写操作后刷新
```
### C-AGENT-MANAGE-API@1（S6-B 提供，S6-C 消费）
- 严格按 `docs/API/01_API接口规范.md` §8：前缀 `/api/v1/admin/agents`（ADMIN）；`AgentOut/AgentCreate/AgentUpdate/AgentRunLogOut` 字段、状态码、内置保护（内置五类不可删、master 不可禁用）、写操作审计 `AGENT_*`、执行日志只读——**逐字段照契约，不得增删**。
- 变量名 `admin_agents_router`（prefix `/api/v1/admin`，paths `/agents*` 与 `/agent-runs`），在 `main.py` 装配一次。

## 四、验收标准（阶段 6）

1. **手册 §10.6 五案例**通过（Campus QA / Academic / Campus Life / Service / 多 Agent 顺序协作），执行日志 `agents_involved` 可见；
2. Agent 管理 8 端点契约测试全绿（含内置保护、审计、日志只读）；
3. 前端 `tsc --noEmit` + `vite build` 0；Agent 管理页 CRUD/启停/日志可用；
4. **纯净全量回归 0 failed**（`git archive` 隔离实跑）；
5. **module-04 独立审查通过**（Antigravity，P0/P1 清零；含浏览器 Agent 管理实测）。

## 五、风险与约束

| 风险 | 缓解 |
|---|---|
| `chat/service.py` 增量改动影响已验收的 SSE 边界 | 仅替换调度点为 orchestrator、填充可选字段；保持五帧结构与错误分层；专项回归 |
| S6-A/B 同模块并发 | 写集严格互斥（A: registry/orchestrator/skills/service；B: admin_agents_router/admin_schemas/main.py/tests_admin） |
| 意图覆盖不足 | intent_router 现有意图集合先核对，缺 ACADEMIC/CAMPUS_LIFE 映射则小补（A 负责） |
| 无真实模型时五案例验证 | 沿用 pytest mock fixture（按文本返回意图 JSON + 知识 mock），如实标注非真实模型 |