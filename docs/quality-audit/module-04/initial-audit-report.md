# module-04 独立质量初审报告（阶段 6：五类业务 Agent 系统与 Agent 管理后台）

- 审查批次：`module-04`（CM-AI-005 / CM-ADMIN-001 / CM-ADMIN-002）
- 审查对象：Commit `b352887`（19 文件，阶段 6 代码）+ `115452e`（五案例测试与自测报告）
- 审查依据：《CampusMind 全流程开发操作手册 V1.1》第十章、`docs/quality-audit/module-04/development-summary.md` §四、`docs/API/01_API接口规范.md` §8
- 审查方：Google Antigravity（独立只读审查，未修改任何项目源码）
- 审查时间：2026-12-05

---

## 一、审查结论

**有条件通过（需修复 3 项 P1 后进入复测）。**

- 缺陷汇总：**0×P0 / 3×P1 / 1×P2 / 4×P3**
- 亮点肯定：
  - 前端 `tsc --noEmit`、`vite build`（2020 modules）均 0 错误；后端全量 `pytest` **111 passed / 0 failed**（92.97s）。
  - Agent 管理端 8 个端点权限守卫（`ADMIN` 专属）、内置保护（五类不可删、`master` 不可禁用）、写操作同事务审计日志（`AGENT_CREATE`/`UPDATE`/`DELETE`/`TOGGLE`）、跨租户 404 隔离均实现规范。
  - 浏览器实测 `/admin/agents` 列表、测试、新建、编辑、禁用测试、删除全流程及 `/app/chat` 多 Agent 协作标签（`由 academic、service Agent 协作完成`）均正常渲染，无控制台报错。

---

## 二、问题清单

### P1（必须修复，阻断验收）

#### M04-P1-01：并行模式分类检索误用共享 `self._session`，破坏 AsyncSession 并发隔离
- **位置**：`backend/app/modules/chat/agents/orchestrator.py:295-326`
- **现象与根因**：
  - `PARALLEL` 分支（第 160–172 行）专门为每个并行 Agent 创建独立 `item_session` 并传入 `_retrieve(..., session=item_session)` → `_search_categories(embedding, categories, session)`。
  - 但 `_search_categories` 第 326 行忽略了入参 `session`，直接执行 `await self._session.execute(stmt)`。
  - 当两个带 `knowledge_categories` 的 Agent（如 `academic` + `service`）并行执行时，会并发复用同一个 `self._session`，触发 SQLAlchemy 并发会话冲突。
- **修复建议**：将第 326 行改为 `rows = (await session.execute(stmt)).all()`，并补充并行分支带分类检索的集成回归用例。

#### M04-P1-02：禁用内置 Agent 后未降级为 GENERAL，仍重新调度原 Skill 执行
- **位置**：`backend/app/modules/chat/agents/orchestrator.py:95-107`
- **现象与根因**：
  - 当 `agent_registry` 中其他 Agent 启用、仅将 `academic` 设为 `enabled=False` 时，`ACADEMIC` 意图进入 `resolve_plan()` 后第 98 行过滤掉 `academic`，此时 `items` 为空。
  - 第 104–106 行兜底逻辑执行 `get_skill_for_intent(intent.intent_type)`，直接重新返回 `AcademicSkill` 并将 `items` 设为 `[("academic", _ACADEMIC)]`，导致**已禁用的 Agent 依然参与调度**，违背 `development-summary.md` §四第 4 条“禁用→不参与调度→降级 GENERAL”。
- **独立探针复现**：`PROBE_DISABLED_PLAN: agents=['academic'], skill=AcademicSkill`（`academic.enabled=False`、`campus_qa.enabled=True` 场景）。
- **修复建议**：当 `enabled` 非空且 `candidate_keys` 全部被禁用过滤导致 `items` 为空时，应明确降级为 `[("general", get_skill_for_intent("GENERAL"))]`，不得再按原 `intent.intent_type` 复活被禁用的专属 Skill；并补充端到端回归测试。

#### M04-P1-03：顺序协作模式所有 Agent 均失败时误判为 `PARTIAL`，未抛出 `AiProviderUnavailableError` 且落库空回复
- **位置**：`backend/app/modules/chat/agents/orchestrator.py:245-254, 270-271`
- **现象与根因**：
  - `SEQUENTIAL` 模式下（如 `["academic", "service"]`），第 247/251 行判断 `status = "FAILED" if len(plan.items) == 1 and not involved else "PARTIAL"`。当 `len(plan.items) > 1` 且**全部 Agent 均失败**时，`involved` 为空但 `status` 仍为 `"PARTIAL"`，导致第 270 行 `if status == "FAILED": raise AiProviderUnavailableError(...)` 永不触发。
  - 下游 `chat/service.py` 据此发出 `event: done`（`model_name: null`、`usage: 0/0`），持久化一条空内容的 assistant 消息，前端渲染 `(模型未返回内容)` 并标注 `由 academic、service Agent 协作完成`，同时运行日志误记为 `部分完成`。
- **独立探针 + 浏览器现场复现**：
  - 探针输出：`PROBE_SEQ_ALL_FAIL_RESULT: raised=False, last_status=PARTIAL`。
  - 浏览器实测 `/app/chat` 发送 `选课怎么办理流程`（上游不可用场景），前端直接展示 `(模型未返回内容)` + `由 academic、service Agent 协作完成`，`/admin/agents` 运行日志记录 `状态=部分完成`、`结果摘要=AI_PROVIDER_UNAVAILABLE`（见截图 `screenshots/audit_admin_agent_runs.png`）。
- **修复建议**：在顺序模式循环结束后增加 `if not involved: status = "FAILED"`（与并行模式第 221–222 行 `if ok == 0: status = "FAILED"` 保持一致），确保全部失败时按契约抛出 `AiProviderUnavailableError`、走 SSE `error` 帧且不写 `done` 与空消息。

---

### P2（建议修复）

#### M04-P2-01：有限自主常量 `TASK_TIMEOUT_SECONDS` 与 `MAX_TOOL_CALLS` 仅定义未生效
- **位置**：`backend/app/modules/chat/agents/orchestrator.py:42-43`
- **现象**：`TASK_TIMEOUT_SECONDS = 30` 与 `MAX_TOOL_CALLS = 3` 定义后在全文件零引用。顺序模式 3 个 Agent 各 20s 最高可达 60s，超出整任务 30s 上限。
- **修复建议**：在 `execute()` 外层增加 `asyncio.timeout(TASK_TIMEOUT_SECONDS)` 整任务超时控制（或按剩余预算收缩单 Agent 超时）；工具调用计数上限在工具执行入口显式约束。

---

### P3（体验与代码整洁度，可选优化）

1. **M04-P3-01**（`frontend/src/pages/workspace/ChatPage.tsx:51-57`）：`INTENT_LABEL` 未补充 `ACADEMIC`（如“教务学业”）和 `CAMPUS_LIFE`（如“校园生活”），命中这两类意图时不显示意图徽章。
2. **M04-P3-02**（`frontend/src/pages/admin/AdminAgentsPage.tsx:201-208, 657`）：后端 `AgentCreate.duty_prompt` 要求 `min_length=1`，前端表单未标 `*` 且未做非空校验，空提交直接触发后端 400。
3. **M04-P3-03**（`frontend/src/pages/admin/AdminAgentsPage.tsx:377`）：浏览器实测 `/admin/agents` 列表中 `内置` 徽章在窄列下文字竖向折行（`内`/`置`），建议加 `shrink-0 whitespace-nowrap`。
4. **M04-P3-04**（`backend/app/modules/chat/service.py:45` & `registry.py:18`）：`service.py` 的 `RETRIEVAL_INTENTS` 未同步加入 `ACADEMIC`/`CAMPUS_LIFE`（导致 `meta.stage` 返回 `generating` 而非 `retrieving_knowledge`）；`registry.py` 进程级缓存直接存 detached ORM 实例，建议改为只读 dataclass/DTO。

---

## 三、验证证据汇总

| 验证项 | 结果 | 说明 |
|---|---|---|
| 前端 `tsc --noEmit` | PASS（0） | 零类型错误 |
| 前端 `vite build` | PASS（0） | 2020 modules，5.22s |
| 后端全量 `pytest` | **111 passed / 0 failed** | 隔离库 `campusmind_m04_audit` + Redis DB14，92.97s |
| 独立边界探针 | 复现 2 项缺陷 | `PROBE_DISABLED_PLAN` 复现 M04-P1-02；`PROBE_SEQ_ALL_FAIL_RESULT` 复现 M04-P1-03 |
| 真实浏览器 `/admin/agents` | CRUD/启停/测试/保护 PASS | 5 个内置 Agent 徽章与按钮禁用状态正确；自定义 Agent 增改禁测删闭环通过 |
| 真实浏览器 `/app/chat` + 运行日志 | 标签渲染 PASS，全失败降级 FAIL | 现场复现 M04-P1-03（空回复 + `部分完成`） |

截图证据：
- `screenshots/audit_admin_agent_runs.png`（宿主机核实截图：`/admin/agents` 运行日志页，展示 `SERVICE_GUIDE` / `academic、service` / `顺序协作` / `部分完成` / `AI_PROVIDER_UNAVAILABLE`）
- `screenshots/audit_admin_agents_list.png`（辅助参考：`/admin/agents` 列表页）
- `screenshots/audit_chat_agent_badge.png`（辅助参考：`/app/chat` 对话页及 Agent 协作标签）

---

## 四、复测重点清单（供修复轮使用）

1. 验证 `M04-P1-01`：并行模式双分类检索严格使用独立 `item_session`，无共享 `self._session` 调用。
2. 验证 `M04-P1-02`：禁用 `academic`（或任一内置业务 Agent）后，对应意图不再调度原 Skill，明确降级为 `GENERAL`。
3. 验证 `M04-P1-03`：顺序模式全部 Agent 失败时，记录 `status=FAILED`、抛出 `AiProviderUnavailableError`、SSE 仅发 `error` 帧不发 `done`、不落库空回复。
4. 验证 `M04-P2-01`：`TASK_TIMEOUT_SECONDS` 整任务超时生效。
5. 浏览器复测 `/admin/agents` 与 `/app/chat`（正常流式回答 + `由 academic、service Agent 协作完成` 标签 + 运行日志 `成功` 状态）。
