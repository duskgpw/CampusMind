# module-04 修复任务说明（M04-P1-01~03 / P2-01 / P3，依据 initial-audit-report.md）

- 依据：`docs/quality-audit/module-04/initial-audit-report.md`（有条件通过：0×P0 / 3×P1 / 1×P2 / 4×P3）
- 基线：阶段 6 代码 `b352887` + 测试 `115452e`
- 纪律：不改字段名/响应结构；修复后交 Antigravity module-04 复测；不得自行标记验收。

## R6-01：后端修复（写集：`chat/agents/orchestrator.py`、`chat/agents/registry.py`、`chat/service.py`、`tests/test_agents.py`）

### P1（必修复）
1. **M04-P1-01 并行分类检索会话隔离**：`orchestrator._search_categories` 第 ~326 行忽略入参 `session` → 改 `rows = (await session.execute(stmt)).all()`；确保 PARALLEL 分支使用各自 `item_session`。新增回归：academic(分类 academic_affairs)+service(分类 service_guides) 并行执行不触发并发会话冲突、两路均返回。
2. **M04-P1-02 禁用 Agent 降级 GENERAL**：`resolve_plan()` 当 `enabled` 非空且候选 key 全被禁用过滤导致 `items` 为空时，必须 `items=[("general", get_skill_for_intent("GENERAL"))]`，**不得**按 `intent.intent_type` 复活原专属 Skill。新增回归：`academic.enabled=False`、`campus_qa.enabled=True`，ACADEMIC 意图 → 计划为 general。
3. **M04-P1-03 顺序全失败判 FAILED**：`SEQUENTIAL` 循环结束后增加 `if not involved: status = "FAILED"`（与并行 `if ok == 0: FAILED` 一致）；确保全部失败 → `raise AiProviderUnavailableError`，下游 SSE 仅 error 帧、不写 done、不落库空 assistant。新增回归：academic+service 顺序全失败 → 抛 AiProviderUnavailableError、`agent_run_logs.status=FAILED`、无空 assistant 持久化。

### P2
4. **M04-P2-01 有限自主生效**：`execute()` 外层以 `asyncio.timeout(TASK_TIMEOUT_SECONDS=30)` 包裹整任务（或按剩余预算收缩单 Agent 超时），超限中止并按失败语义处理；工具调用计数在工具入口以 `MAX_TOOL_CALLS=3` 显式约束。新增回归：整任务超时用例（虚拟/缩短超时）。

### P3-04
5. **RETRIEVAL_INTENTS 同步**：`chat/service.py` 的 `RETRIEVAL_INTENTS` 补 `ACADEMIC`/`CAMPUS_LIFE`（使 meta.stage 正确为 retrieving_knowledge）；`chat/agents/registry.py` 进程级缓存改为**只读 DTO/dataclass**（避免 detached ORM 实例被跨会话访问）。

**验证**：compileall；容器 `pytest tests/test_agents.py tests/test_chat_and_rag.py` 全绿；汇报真实退出码。

## R6-02：前端修复（写集：`pages/workspace/ChatPage.tsx`、`pages/admin/AdminAgentsPage.tsx`）

1. **M04-P3-01**：`ChatPage.tsx` `INTENT_LABEL` 补 `ACADEMIC`（如“教务学业”）与 `CAMPUS_LIFE`（如“校园生活”）。
2. **M04-P3-02**：`AdminAgentsPage.tsx` `duty_prompt` 表单字段标 `*` 并做非空校验（与后端 `min_length=1` 一致）。
3. **M04-P3-03**：`AdminAgentsPage.tsx` 「内置」徽章加 `shrink-0 whitespace-nowrap`。
**验证**：`npx --no-install tsc --noEmit` 0；`npm run build` 0（宿主）。

## 收口
主控提交修复 Commit（独立于阶段 6 原 Commit）→ 测试部署基于纯净 Commit 复跑全量 0 failed → 交 Antigravity module-04 复测（重点见初审报告 §四 复测清单 1~5，含浏览器正常流式 + 协作标签 + 运行日志成功状态）。