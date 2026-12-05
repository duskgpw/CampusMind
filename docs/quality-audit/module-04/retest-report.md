# module-04 独立质量复测报告（第二轮）

- 复测对象：Commit `3e17ed8`（fix: module-04 修复，6 文件 +350/−15）；文档提交 `08d2533` 为 HEAD
- 依据：《CampusMind 全流程开发操作手册 V1.1》第十章补充.7 / 补充.9 / 补充.10；初审报告 `initial-audit-report.md`；`fix-record.md` §五
- 复测方：Google Antigravity（独立只读审查，未修改任何项目源码）
- 复测时间：2026-12-05

---

## 一、原始问题修复情况

| 编号 | 问题 | 复测方式 | 结论 |
|---|---|---|---|
| M04-P1-01 | 并行分支 `_search_categories` 误用 `self._session` | 源码（`orchestrator.py:375` 改为 `session.execute(stmt)`）+ 新增用例 `test_search_categories_uses_passed_session`、`test_orchestrator_parallel_dual_category_isolation` 均通过 | **已修复** |
| M04-P1-02 | 禁用内置 Agent 后未降级 GENERAL，仍复活原 Skill | 源码（`orchestrator.py:105-112`）+ 探针：`RETEST_DISABLED_PLAN: agents=['general'], skill=GeneralSkill`；**但该修复引入了 `OUT_OF_SCOPE_PRIVATE` 被误降级为 `GENERAL` 的新 P1 回归（见第二节）** | **引入新问题** |
| M04-P1-03 | 顺序模式全失败误判 `PARTIAL`、发 `done`、落空回复 | 源码（`orchestrator.py:298-301`）+ 探针：`RETEST_SEQ_ALL_FAIL: raised=AiProviderUnavailableError, last_status=FAILED` + 浏览器实测 `/app/chat` 顺序全失败已正确走 SSE `error` 帧（`AI 回答失败(AI_PROVIDER_UNAVAILABLE)`），不再落库空回复 | **已修复** |
| M04-P2-01 | `TASK_TIMEOUT_SECONDS` / `MAX_TOOL_CALLS` 未生效 | 源码（`execute` 外层 `asyncio.timeout(TASK_TIMEOUT_SECONDS)`；`run_builtin_tools` 计数约束）+ 用例 `test_orchestrator_task_timeout` 通过 | **已修复** |
| M04-P3-01 | `ChatPage.INTENT_LABEL` 缺少 `ACADEMIC`/`CAMPUS_LIFE` | 源码确认已补全 `'教务学业'` / `'校园生活'` | **已修复** |
| M04-P3-02 | `AdminAgentsPage` 表单 `duty_prompt` 缺 `*` 与非空校验 | 源码 + 浏览器实测：`职责提示词(duty_prompt) *` 已显示且加 `required` 与提交校验 | **已修复** |
| M04-P3-03 | `/admin/agents` `内置` 徽章文字竖向折行 | 源码（`shrink-0 whitespace-nowrap`）+ 浏览器实测：5 个 `内置` 徽章均单行显示（~33px×16px） | **已修复** |
| M04-P3-04 | `service.py` `RETRIEVAL_INTENTS` 漏项；`registry.py` 缓存 detached ORM | 源码确认已补全 `ACADEMIC`/`CAMPUS_LIFE`；缓存改为 frozen `AgentRegistryDTO` | **已修复** |

---

## 二、新发现的问题

### 1. [P1 / 阻断] `M04-R2-P1-01`：`agent_registry` 非空时，`OUT_OF_SCOPE_PRIVATE` 绕过隐私确定性拦截误走 `GeneralSkill`
- **位置**：`backend/app/modules/chat/agents/orchestrator.py:104-112`
- **根因**：`M04-P1-02` 修复将 `if not items:` 改为 `if enabled: items = [("general", get_skill_for_intent("GENERAL"))]`。但在生产环境（`init-system` 已写入 5 个内置 Agent，`enabled` 恒非空），用户提问 `"查我的成绩"` 等个人隐私问题时：
  1. `quick_route` 返回 `OUT_OF_SCOPE_PRIVATE`，`derive_plan` 返回 `agents=[]`；
  2. `agent_registry` 中无 Agent 配置 `OUT_OF_SCOPE_PRIVATE`，导致 `items` 为空；
  3. 命中 `if enabled:` 分支，直接路由到 `GeneralSkill`（**绕过 `OutOfScopePrivateSkill` 确定性拦截，违规调用上游 LLM 并扣减用户当日额度**）。
- **独立探针复现**：`RETEST_OOS_PLAN: agents=['general'], skill=GeneralSkill`（预期应为 `OutOfScopePrivateSkill`）。
- **修复建议**：在 `resolve_plan()` 顶部或 `if not items:` 之前，对 `intent.intent_type == "OUT_OF_SCOPE_PRIVATE"` 显式固定返回 `AgentPlan(agents=["out_of_scope_private"], execution_mode="SINGLE", items=[("out_of_scope_private", get_skill_for_intent("OUT_OF_SCOPE_PRIVATE"))])`，并补充“注册表非空时隐私意图仍走确定性拦截”的回归用例。

### 2. [P2 / 建议修复] `M04-R2-P2-01`：编排全失败抛异常时，`agent_run_logs` 失败记录随主事务回滚丢失
- **位置**：`backend/app/modules/chat/agents/orchestrator.py:381`（`_write_log` 仅 `flush()` 未独立提交）
- **浏览器实测现象**：`/app/chat` 触发 `AI_PROVIDER_UNAVAILABLE`（`status=FAILED`）并抛出 `AiProviderUnavailableError` 后，`/admin/agents` 的 `运行日志` 页显示 `暂无执行日志`（`共 0 条`）。因为 `chat/service.py` 捕获 `AppError` 发 `error` 帧后未提交主 session，导致已 `flush` 的 `FAILED` 运行日志被回滚。
- **修复建议**：`_write_log()` 使用独立短事务（`async with SessionLocal() as log_session:`）落库并 `commit()`，确保 `FAILED` / `TASK_TIMEOUT` 运行日志在主链路抛异常时也能持久化可见。

---

## 三、回归测试结果

| 项目 | 结果 |
|---|---|
| 前端 `tsc --noEmit` + `vite build` | **通过**（`TSC_EXIT=0`，`VITE_EXIT=0`，2020 modules，4.33s） |
| 后端全量 `pytest` | **116 passed / 0 failed**（92.11s，含新增 5 项回归用例） |
| 独立边界探针 | `M04-P1-02`、`M04-P1-03` 均通过；**复现新 P1 回归 `M04-R2-P1-01`** |
| 真实浏览器 `/admin/agents` | `内置` 单行显示与 `duty_prompt *` 校验 **PASS** |
| 真实浏览器 `/app/chat` | `M04-P1-03` 失败走 SSE `error` 帧且不落空回复 **PASS**；`FAILED` 运行日志因事务回滚未入库（见 `M04-R2-P2-01`）；Mock LLM 正常流式返回与 `成功` 运行日志因上游不可用未能复现 |

---

## 四、仍然存在的风险

1. **`M04-R2-P1-01`（P1）**：生产环境（注册表已初始化）下，所有隐私意图（查成绩/查余额/查课表等）均会绕过确定性拦截，产生多余 LLM 费用并存在幻觉风险。
2. **`M04-R2-P2-01`（P2）**：生产排障时，所有全失败/超时的 Agent 执行记录在后台 `运行日志` 中不可见。
3. 真实外部模型 Key 的端到端流式联调仍待项目负责人配置真实 Key 后验证。

---

## 五、最终复测结论（第三轮轻量复测更新 · `e846014`）

**通过。**

- 第二轮复测新发现的 2 项问题在 Commit `e846014` 中均已**已修复**：
  - `M04-R2-P1-01`（P1）：`orchestrator.py` `resolve_plan()` 顶部对 `OUT_OF_SCOPE_PRIVATE` 做确定性拦截，独立探针实测 `RETEST_OOS_PLAN: agents=['out_of_scope_private'], skill=OutOfScopePrivateSkill`，且新增用例 `test_out_of_scope_private_respected_when_registry_nonempty` 通过。
  - `M04-R2-P2-01`（P2）：`_write_log()` 改用独立 `SessionLocal()` 短事务 `commit()`，新增用例 `test_failed_run_log_persisted_independently` 通过。
- 专项回归（`test_agents.py` / `test_agents_admin.py` / `test_agents_cases.py` / `test_chat_and_rag.py`）**38 passed / 0 failed**（33.30s），探针 3 项（禁用降级 `GENERAL`、隐私确定性拦截、顺序全失败 `FAILED` + 抛 `AiProviderUnavailableError`）全部符合预期。

## 六、是否建议项目负责人验收

**建议正式验收 module-04（阶段 6，`e846014`）。** 真实外部 LLM Key 的端到端流式联调可随阶段 5/6 统一在配置真实 Key 后验收，当前即可推进阶段 7/8。
