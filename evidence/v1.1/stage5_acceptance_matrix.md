# CampusMind V1.1 阶段 5 验收矩阵（`stage5_acceptance_matrix.md`）

- 时间：2026-12-12
- 基线：`bfa573c`（P0-08）+ F1/F2/F3 修复（未提交，见 `stage5_realmodel_fix.md`）
- 结论：**B（不可交付）** —— 剩余项见 §4

## 1 阻断红线

| 编号 | 结果 | 证据 |
|---|---|---|
| BLK-01 跨用户隔离 | **PASS** | `stage5_backend.txt`（G-06 场景 20 项 PASS，含跨用户 404/403） |
| BLK-02 未授权不执行 | **PASS** | T3 用例（4 端点无 task_id 409 + 0 增长、注入被拒）+ F1 真模型闭环（确认前仅草案） |
| BLK-03 不虚构成功 | **PASS** | T3：事务内失败 0 增长且任务 failed、回查失败 409 VERIFICATION_FAILED + reconciliation |
| BLK-04 不破坏公共服务 | **FAIL** | A1 PASS（256 passed）；**A2 FAIL**（R2 27/32、failed 2）；A3/A4/A5 本轮未单独扫描（BLOCKED）；M1 待人工 |
| BLK-05 有真实状态变化 | **PASS** | T3 时间戳断言 + F1 真模型 confirm 后 `RP-20261212-0001`/task completed/执行记录 |

## 2 17 项用例

| 项 | 结果 | 说明 |
|---|---|---|
| T-01 角色识别 | PASS（截图待人工） | 侧栏按角色挂载；`student1/teacher1` 登录与路由实测 |
| T-02 资料权限 | PASS | 关键字段 PATCH 403、白名单成功、跨用户 404 |
| T-03 学生间隔离 | 部分（截图待人工） | 后端隔离用例 PASS；浏览器截图未执行 |
| T-04 教师/学生隔离 | 部分（截图待人工） | 同上 |
| T-05 联合检索 | 部分（截图待人工） | `scope` 与 G-08 用例 PASS；双域角标截图未执行 |
| T-06 记忆调用 | 部分（截图待人工） | 偏好/未确认记忆用例 PASS；页面截图未执行 |
| T-07 Agent 路由 | 部分 | 32 题实测 route/agents 分布正常；六场景 `agent_run_logs` 导出未执行（BLOCKED） |
| T-08 多 Agent 协作 | PASS | Q29/Q30 真模型 PASS（F2 后） |
| T-09 工具参数 | PASS | 非法参数拒绝、身份覆写 |
| T-10 业务工具权限 | PASS | 学生教师工具 403 + DENIED |
| T-11 学习计划闭环 | **PASS（真模型）** | F1：confirmation_required → confirm 200 → 任务 completed + 日程 |
| T-12 通知发布/已读 | 部分 | 后端闭环与 recipients 基数 PASS；教师真模型发布未实测（截图待人工） |
| T-13 执行失败 | PASS | 事务内失败/回查失败/扫描件 failed |
| T-14 状态追踪 | PASS | 状态机、取消、409、轨迹截断 |
| T-15 原有回归 | PASS | 256 passed、tsc 0、build 0、迁移往返 38→19→38 |
| T-16 任务恢复 | PASS（真实重启未自动化） | 超时回收、verification NULL、幂等 |
| T-17 批量已读 | PASS | `updated_count` 递减至 0 |
| P1 报修/奖学金/作业提醒 | PASS | 报修真模型闭环（RP 单号）；奖学金预检 mock 区分；作业提醒仅 missing/late |

## 3 证据包索引

| 类别 | 文件 |
|---|---|
| 自动化 | `pytest_baseline.txt`、`pytest_v11_batch1.txt`、`pytest_v11_p0_06/07.txt`、`stage5_backend.txt`、`eval32_run.json`、`eval32_report_raw.md` |
| 接口/SSE | `runtime_migration_smoke.txt`、`stage5_realmodel.md`、`stage5_realmodel_fix.md`（F1 frames + confirm） |
| DB 快照 | `stage5_db_snapshot.txt`（37 表/64/seed NO_DIFF） |
| 浏览器 | `stage5_browser.md`（清单 + 14 项截图命名）；`screenshots/` **待人工补入** |

## 4 剩余项（决定 B）

1. **A2（BLK-04）**：R2 27/32（84.4%）、failed 2；Q07/Q19 长文截断波动、Q27 弱相关拒答语义缺失。需追加生成约束（单 Agent 输出上限/拒答阈值）后重跑至 `failed=0` 且 ≥29/32。
2. **T4 浏览器截图**：按 `stage5_browser.md` 人工执行 14 项并归档 `screenshots/`。
3. **M1**：Q24/Q31/Q32 前置条件布置与人工判定，写入 `eval32_manual_review.md`。
4. **A3/A4/A5**：XML 泄漏扫描、citations document_id/chunk 归属匹配、`finish_reason != length` 全量导出。
5. **D3 环境**：`tls_bridge` 需常驻；重启后需重跑。
6. 代码修复（F1/F2/F3）尚未提交 git。

## 5 结论

**B（不可交付）**：BLK-04 A2 未达标、浏览器截图与 M1 未完成。F1 已打通真模型确认闭环，F2 已使 Q29/Q30 通过，Q19 路由误伤已修；剩余为长文截断/拒答语义的稳定性与人工验收项。