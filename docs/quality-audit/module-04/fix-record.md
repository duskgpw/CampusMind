# module-04 修复记录（fix-record）

- 修复批次：module-04（阶段 6 五类业务 Agent + Agent 管理后台）初审 P1/P2/P3 定向修复
- 审查报告：`docs/quality-audit/module-04/initial-audit-report.md`（0×P0 / 3×P1 / 1×P2 / 4×P3，有条件通过）
- 基线：阶段 6 代码 `b352887` + 测试 `115452e`
- **修复 Commit：`3e17ed8`**（6 文件 +350/−15：orchestrator/registry/service/test_agents + ChatPage/AdminAgentsPage）

## 一、P1 修复（3/3）

| 编号 | 问题 | 修复 | 回归 |
|---|---|---|---|
| M04-P1-01 | 并行分支 `_search_categories` 忽略入参 session 用 `self._session`（并发会话冲突） | 改为 `session.execute(stmt)`；并行各 `item_session` 真正隔离 | `test_search_categories_uses_passed_session` + `test_orchestrator_parallel_dual_category_isolation`（academic_affairs+service_guides 并行，双路独立 session、双文档引用、双 delta） |
| M04-P1-02 | 禁用内置 Agent 后兜底按 intent 复活原 Skill（未降级 GENERAL） | `resolve_plan`：enabled 非空且 items 空 → `[("general", GENERAL)]`，不再复活被禁用专属 Skill | `test_resolve_plan_disabled_agent_falls_back_to_general` |
| M04-P1-03 | SEQUENTIAL 全失败误判 PARTIAL、发 done、落空 assistant | 循环后 `if not involved: status="FAILED"` → 抛 `AiProviderUnavailableError`（SSE error、不写 done、不落空 assistant） | `test_orchestrator_sequential_all_failed`（抛异常/日志 FAILED/无 delta） |

## 二、P2 修复（1/1）

| 编号 | 修复 | 回归 |
|---|---|---|
| M04-P2-01 | `execute` 外层 `asyncio.timeout(TASK_TIMEOUT_SECONDS=30)` 整任务超时（超时置 FAILED、error_code=TASK_TIMEOUT、抛 AiProviderUnavailableError）；`MAX_TOOL_CALLS=3` 在 `service.run_builtin_tools` 入口计数约束 | `test_orchestrator_task_timeout` |

## 三、P3 修复（4/4）

| 编号 | 修复 |
|---|---|
| M04-P3-01 | `ChatPage.INTENT_LABEL` 补 `ACADEMIC:'教务学业'`、`CAMPUS_LIFE:'校园生活'` |
| M04-P3-02 | `AdminAgentsPage` duty_prompt 标 `*` + 非空校验（与后端 min_length=1 一致） |
| M04-P3-03 | `内置` 徽章加 `shrink-0 whitespace-nowrap` |
| M04-P3-04 | `chat/service.py RETRIEVAL_INTENTS` 补 ACADEMIC/CAMPUS_LIFE（meta.stage 正确）；`registry.py` 缓存改只读 `AgentRegistryDTO`（frozen dataclass，避免 detached ORM） |

## 四、实跑验证（真实退出码）

| 项 | 结果 |
|---|---|
| compileall（chat） | exit 0 |
| 专项 `pytest tests/test_agents.py tests/test_chat_and_rag.py` | **22 passed，exit 0** |
| **纯净 `3e17ed8` 全量**（git archive 隔离，主控实跑） | **116 passed / 0 failed，exit 0**（73.77s；较修复前 111 增加 5 个回归用例） |
| 前端（D7） | `tsc --noEmit` 0；`npm run build` 0（2020 modules） |

## 五、复测请求（Antigravity module-04）

按初审报告 §四 复测清单：
1. 并行双分类严格用独立 session（无 `self._session`）；
2. 禁用 academic 等内置 Agent → 对应意图降级 GENERAL；
3. 顺序全失败 → status=FAILED、抛 AiProviderUnavailableError、SSE 仅 error 帧、无空回复；
4. `TASK_TIMEOUT_SECONDS` 整任务超时生效；
5. 浏览器复测 `/admin/agents` 与 `/app/chat`（正常流式 + 「由 academic、service Agent 协作完成」标签 + 运行日志「成功」状态）。

> 未验证项（如实）：真实模型/Embedding 端到端（无 Key）；本轮复测仍以 mock 上游为主，真实联调需负责人配 Key 后另行验证。
## 六、第二轮修复（module-04 复测后，Commit `e846014`）

复测报告：`docs/quality-audit/module-04/retest-report.md`（不通过：新 P1 + 新 P2）。已定向修复：

| 编号 | 问题 | 修复 | 回归 |
|---|---|---|---|
| **M04-R2-P1-01** | `agent_registry` 非空（生产常态）时 `OUT_OF_SCOPE_PRIVATE` 误降级 GENERAL，绕过隐私确定性拦截并消耗额度 | `resolve_plan` **顶部确定性拦截**：`intent_type == "OUT_OF_SCOPE_PRIVATE"` 直接返回 `AgentPlan(agents=["out_of_scope_private"], execution_mode="SINGLE", items=[("out_of_scope_private", OutOfScopePrivateSkill)])`，不受 `enabled` 影响、零模型调用 | `test_out_of_scope_private_respected_when_registry_nonempty` |
| **M04-R2-P2-01** | 全失败/TASK_TIMEOUT 的 `agent_run_logs` 随主事务回滚丢失（`/admin/agents` 运行日志 0 条） | `_write_log` 改用**独立 `SessionLocal()` 短事务 commit**（异常仅 warn 不阻断）；移除 `self._session.flush` | `test_failed_run_log_persisted_independently`（主 session rollback 后仍可查到 FAILED 行） |

- 验证：`compileall` 0；专项 `test_agents.py + test_chat_and_rag.py` **24 passed**；**纯净 `e846014` 全量 118 passed / 0 failed**。
- 复测请求（轻量）：① 注册表非空时隐私意图「查我的成绩」→ 仅 `out_of_scope_private`、零模型调用、不扣额度；② 全失败后 `/admin/agents` 运行日志可见 FAILED 记录。