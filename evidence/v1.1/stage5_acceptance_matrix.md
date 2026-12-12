# CampusMind V1.1 阶段 5 验收矩阵（`stage5_acceptance_matrix.md`）

- 时间：2026-12-12（A5/T-07/Q24 收口后）
- 基线：`e72e366` + 第二轮终版改动（未提交）
- 结论：**B（不可交付）** —— 剩余项见 §4

## 1 阻断红线

| 编号 | 结果 | 证据 |
|---|---|---|
| BLK-01 跨用户隔离 | **PASS** | `stage5_backend.txt`（G-06 场景 20 项） |
| BLK-02 未授权不执行 | **PASS** | T3 用例 + F1 真模型闭环 |
| BLK-03 不虚构成功 | **PASS** | T3：事务内 0 增长/failed；回查失败 409 + reconciliation |
| BLK-04 不破坏公共服务 | **PASS（自动项）** | A1 256 passed；A2 29/32 failed=0；A3 0；A4 0；A5 32/32 非空 stop、length=0 |
| BLK-05 有真实状态变化 | **PASS** | T3 时间戳 + F1 `RP-20261212-0001` |

## 2 17 项用例

| 项 | 结果 | 说明 |
|---|---|---|
| T-01~T-06 | PASS（自动）/ 截图待人工 | 角色、资料 403、隔离、联合检索、记忆（后端用例） |
| **T-07** | **PASS 6/6** | `t07_agent_run_logs.json` |
| T-08 多 Agent | PASS | Q29/Q30 |
| T-09/T-10 | PASS | 参数与权限 |
| T-11 学习计划 | PASS（真模型） | confirmation → confirm → completed + 日程 |
| T-12 通知 | 部分 | 后端闭环 PASS；真模型发布与截图待人工 |
| T-13/T-14 | PASS | 失败路径、状态机 |
| T-15 回归 | PASS | 256 passed、tsc 0、build 0、迁移往返 |
| T-16/T-17 | PASS | 超时恢复、read-all 幂等 |
| P1 三项 | PASS | 报修闭环、奖学金 mock、作业提醒 missing/late |

## 3 证据索引

| 类别 | 文件 |
|---|---|
| 自动化 | `pytest_baseline.txt`、`pytest_v11_*`、`stage5_backend.txt`、`eval32_run.json`、`eval32_report_raw.md`、`eval32_citations.json`、`a345_scan.md`、`stage5_autocheck_round2.md` |
| 接口/SSE | `runtime_migration_smoke.txt`、`stage5_realmodel*.md`、`m1_probes.json`、`t07_agent_run_logs.json` |
| DB 快照 | `stage5_db_snapshot.txt` |
| 浏览器 | `stage5_browser.md`（14 项命名表）；`screenshots/` 待人工 |

## 4 剩余项（决定 B）

1. **T4 浏览器 14 项截图**（清单已就绪，待人工）。
2. **M1 签核**：Q24 命中验证 PARTIAL（上传文档停用前未被引用）；Q31 需按前置条件重跑一次；Q32 已具备证据。
3. **D3 环境**：`tls_bridge` 需常驻（宿主重启后需重跑；当前 PID 见 `stage5_env.txt` 更新）。
4. 第二轮终版代码/证据未提交。

## 5 结论

**B**：自动项（A1~A5、T-07）已全绿；剩余为 T4 人工截图、M1 签核（Q24 命中定位）与环境常驻说明。