# 阶段 5 未完成项与解除条件（stage5_pending）

- 时间：2026-12-12
- 基线：`bfa573c`（P0-08）；后端全量 **256 passed / 0 failed / 退出码 0**（`evidence/v1.1/stage5_backend.txt`）

## 已完成

| 任务 | 证据 |
|---|---|
| T1 环境刷新 | `evidence/v1.1/stage5_env.txt`（容器 healthy、health 200、stats 401 已加载、preview 200） |
| T2 运行库基线 | `evidence/v1.1/stage5_db_snapshot.txt`（0005、37 表、列宽 64、seed --force NO_DIFF） |
| T3 后端验收 | `evidence/v1.1/stage5_backend.txt` + `backend/tests/test_v11_acceptance_blk.py`（11 用例；映射 PASS 20 / FAIL 0 / BLOCKED 5） |
| T5 真模型 | `evidence/v1.1/stage5_realmodel.md`、`eval32_run.json`、`eval32_report_raw.md`（28/32，failed 1，manual 3） |

## 未完成

| 任务 | 原因 | 解除条件 |
|---|---|---|
| T4 浏览器实测与截图 | ① 内置 `browser` 工具仅能打开 URL，无截图/DOM 断言/点击交互；② 真模型 `confirmation_required` 因路由缺口（D1）不触发，确认卡片无法被真实对话验证 | 决定二：a 人工截图 / b 授权安装 Playwright / c 降级为 URL+接口记录（不截图） |
| T6 验收矩阵与最终 A/B | 依赖 T4；且 D2 使 A2 不达标（28/32=87.5%），D1 使真模型确认闭环不可证 | 决定一：① 修 F1+F2+F3 / ② 只修 F1+F3 / ③ 不修，出 B 结论 |

## 结论口径（未出最终结论）

在 D1/D2 未处理前，任何 T6 结论只能是 **B（不可交付）**，剩余项至少包含：
- BLK-04 A2：32 题 28/32（Q29 SEQUENTIAL 回答在 Master 汇总阶段被截断；按纠偏**保持** `_SUBAGENT_MAX_TOKENS=320` / `_MASTER_MAX_TOKENS=800` 不变，改收紧 `MASTER_MERGE_PROMPT`）
- BLK-02/BLK-05 真模型路径：`confirmation_required` 不触发（`business_execution` 未被路由）
- T-11/T-12 真模型闭环、T4 浏览器截图、M1 人工判定
- 环境 D3：容器 DNS fake-ip 依赖临时 hosts，重启失效

## 不做的事

- 不将 T4 标为完成（截图未执行）。
- 不在未修复情况下出具 A 结论或改写 A2 数字。
- 未授权前不改业务代码。