# CampusMind V1.1 阶段 5 验收矩阵（`stage5_acceptance_matrix.md`）

- 时间：2026-12-12（3 项融合修复 + 全量 `pytest` + T-07 + M1 + 浏览器全流程复测收口）
- 基线：`fc36dae` + 阶段 5 对话主链路融合修复（`orchestrator.py`、`intent_router.py`、`prompts.py`、`skills/base.py`、`skills/configurable.py`、`tests/test_v11_chat_integration.py`）
- 结论：**A（验收通过：安全红线、自动化回归、T-07、M1 人工签核、真实浏览器 14 项端到端全部 PASS）**

## 1 阻断红线（5 / 5 PASS）

| 编号 | 结果 | 证据 |
|---|---|---|
| BLK-01 跨用户隔离 | **PASS** | `stage5_backend.txt` + `S02/S03` 实测（`student2` 列表为空/0命中；`student1` 访教师文档 API `404`、对话 `OUT_OF_SCOPE_PRIVATE` 0 引用）+ `test_v11_chat_integration.py` |
| BLK-02 未授权不执行 | **PASS** | `S06` 确认前 `/app/personal/schedules` 保持 `2` 条 0 新增；确认后才写入 3 条学习日程；`S07` 确认前明确提示「尚未发布」 |
| BLK-03 不虚构成功 | **PASS** | T3 事务回查失败 409 + reconciliation；非待确认任务禁止重复执行；多步对话不虚构已写入 |
| BLK-04 不破坏公共服务 | **PASS** | 全量 `260 passed / 0 failed`（240.53s）；A2 `29/32 failed=0`；M1 `Q24/Q31/Q32` 3/3 PASS；A3 `0`、A4 `0`、A5 `32/32 stop`；T-07 `6/6 PASS` |
| BLK-05 有真实状态变化 | **PASS** | `S06` 报修单 `RP-20261212-0002` 与 `personal_schedules` 实增 3 条（`6aa0b6d2...` 等）；`S07/S08` 通知实发 3 收件人并更新 `read_at`；`S12` 重置 13 类计数 |

## 2 17 项用例与浏览器端到端（S01~S14：14 / 14 PASS）

| 项 | 后端/模型自动 | 真实浏览器实测 | 综合结论 | 说明 |
|---|---|---|---|---|
| T-01 角色识别与菜单 | PASS | `S01` **PASS** | **PASS** | 三角色侧栏可见性与学生查课表实测通过 |
| T-02 个人资料 | PASS | `S05` **PASS** | **PASS** | 只读/可编辑字段与 `PATCH` 白名单一致 |
| T-03/T-04 知识库隔离 | PASS | `S02/S03` **PASS** | **PASS** | 学生间、师生间、API `404` 与对话 0 命中全部实测通过 |
| T-05 联合检索与双域角标 | PASS | `S04` **PASS** | **PASS** | 修复后实测同时命中《奖学金自述草稿》（`我的知识库`）与《电子版学生手册》（`公共知识库`），卡片双域角标完整展示 |
| T-06 记忆与偏好注入 | PASS | `S05` **PASS** | **PASS** | 修复后 `/app/chat` 显式读取并遵循 `STUDY/daily_review`（每日 2h、避开 22 点后）；单测验证未确认记忆/停用偏好严格隔离 |
| T-07 路由与执行边界 | **PASS 6/6** | — | **PASS** | 修复后重跑 `t07_agent_run_logs.json` `6/6 PASS` |
| T-08~T-10 多 Agent/权限/限额 | PASS | `S10/S11` ADMIN 0×403 | **PASS** | — |
| T-11 学习计划确认 | PASS | `S06` **PASS** | **PASS** | 顺序编排 `student_agent → task_planning → business_execution`，避开课表并遵循偏好生成草案，确认卡片点击后实写 3 条日程且任务中心同步 `completed` |
| T-12 教师通知与学生收件 | PASS | `S07/S08/S14` **PASS** | **PASS** | 修复后 `/app/chat` 同一轮次内 `get_class_information → publish_class_notice` 自动弹出确认卡片（3 人），确认发布后教师台可见、学生未读/已读/`read-all` 幂等全通 |
| T-13/T-14 失败路径与任务追踪 | PASS | `S09` **PASS** | **PASS** | 详情轨迹、状态机、禁用复点与取消路径实测通过 |
| T-15 回归与 M1 | PASS | `M1` **3/3 PASS** | **PASS** | `260 passed`、tsc/build 0、Q24（停用前命中+停用后过滤）、Q31（toggle 禁用降级+恢复）、Q32（故障转移）全部实测通过 |
| T-16/T-17 超时/幂等 | PASS | `S14` **PASS** | **PASS** | `student2 read-all` 首调 `1`、次调 `0` |
| 演示台 / 管理端 | PASS | `S10/S11/S12/S13` **PASS** | **PASS** | 演示横幅/徽标、ADMIN 只读 `0×403`、重置 Dialog（13 类计数）、AI 用量 7/30 天全部通过 |

## 3 本轮修复清单（使 S04/S05/S06/S07 闭环）

1. **双域检索与 `Citation.scope`（[orchestrator.py](file:///d:/CampusMind/backend/app/modules/chat/agents/orchestrator.py)、[base.py](file:///d:/CampusMind/backend/app/modules/chat/skills/base.py)、[prompts.py](file:///d:/CampusMind/backend/app/modules/chat/prompts.py)）**：`_retrieve` 在 `HYBRID`、`knowledge_agent`、`personal_assistant`、`campus_rag` 场景按 `owner_id` 顺序接入 `PersonalRetriever` 并构造带 `scope=PUBLIC|PERSONAL` 的 `UnifiedChunk`（G-08 上限 8，保护个人切片不被挤出）；`build_citations` 与 `wrap_untrusted_docs` 透出 `scope`，守住未启用双域时 V1.0 引用结构不变。
2. **多轮工具闭环与写路由（[configurable.py](file:///d:/CampusMind/backend/app/modules/chat/skills/configurable.py)、[intent_router.py](file:///d:/CampusMind/backend/app/modules/chat/intent_router.py)）**：`ConfigurableToolSkill._MAX_TOOL_ROUNDS` 由 `2` 调至 `4`，末轮或已有 `pending_writes` 时禁传 `tools` 确保自然语言收口不丢工具结果，并注入 `ctx.prior_outputs` 与参考时间；`route_intent` 将 `write_action_route` 前置于 `sim_route`，`scene_route` 针对带写入日程意愿的复习计划串行编排 `student_agent → task_planning → business_execution`。
3. **个人偏好/记忆注入（[orchestrator.py](file:///d:/CampusMind/backend/app/modules/chat/agents/orchestrator.py)、[configurable.py](file:///d:/CampusMind/backend/app/modules/chat/skills/configurable.py)）**：为 V1.1 Agent 自动加载 `build_authorized_context(limit=10)`（仅 `is_active=True` 偏好与 `is_confirmed=True` 记忆）并注入 `SkillContext.authorized_context`。

## 4 证据索引与非阻断备注

| 类别 | 文件 |
|---|---|
| 自动化回归 | `pytest_baseline.txt`、`pytest_v11_*`、`stage5_backend.txt`、`eval32_run.json`、`eval32_report_raw.md`、`eval32_citations.json`、`a345_scan.md`、`stage5_autocheck_round2.md` |
| 接口/SSE/M1 | `runtime_migration_smoke.txt`、`stage5_realmodel*.md`、`m1_probes.json`、`t07_agent_run_logs.json`、`eval32_manual_review.md` |
| 浏览器实测 | `stage5_browser.md`、`screenshots/`（22 张 `.png` + `T12-api-notifications.json`） |

- **非阻断备注（如实保留，后续可用小补丁抛光）**：
  1. V1.0 `PUT /api/v1/admin/quota-policies` 提交库更新后在响应序列化 `QuotaPolicyOut.updated_at` 时报错 `500 MissingGreenlet`（当前配额已复原为 `STUDENT=30`）。
  2. 前端对话页存在用户消息短暂双气泡以及 `tool_call` start/end 各自展示为一条进度项的视觉表现。

## 5 最终结论

**A**：V1.1 全部安全阻断红线（`BLK-01~05`）、全量后端回归（`260 passed / 0 failed`）、T-07 六场景（`6/6 PASS`）、M1 人工复核（`Q24/Q31/Q32` `3/3 PASS`）以及真实浏览器 14 项全流程（`14/14 PASS`）均已闭环并通过验证。
