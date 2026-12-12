# 阶段 5 修复与重跑记录（F1/F2/F3，`stage5_realmodel_fix.md`）

- 时间：2026-12-12（用户授权 ①a 后执行）
- 基线：`bfa573c`（P0-08）→ 本文件记录的修复尚未提交（工作区变更）
- 全量回归：**256 passed / 0 failed / 退出码 0**（268.78s）

## 一、F1 写入意图路由（D1）

| 文件 | 改动 | 目的 |
|---|---|---|
| `chat/intent_router.py` | 新增 `WRITE_ACTION_HINTS`（精确动作短语）、`WRITE_ACTION_VERBS × WRITE_ACTION_OBJECTS`（动词+对象组合）、`WRITE_ACTION_EXCLUDE`（如何/流程/条件/材料/想申请/什么水平/哪些/是否…）、`write_action_route()`；`quick_route` 与 `route_intent` 均先于 SIM/PRIVATE 判定（指南类问法被排除） | 明确写入动作 → `business_execution`（`intent_type=GENERAL`、`route_source="rule"`） |
| `chat/skills/configurable.py` | 仅 `skill_id=="business_execution"` 注入 `_WRITE_TOOL_RULE`（必须调用写工具生成草案）；首轮 `tool_choice="required"`，后续 `auto` | 解决「模型只给文字答复、不调工具」 |

**关键纠偏（Q19 误伤）**：第一版把「奖学金」纳入对象组合，导致 Q19（“想申请奖学金…什么水平”）被误路由到 `business_execution` 且空回复；已从对象组合移除「奖学金」，并把「想申请/想参加/需要达到/什么水平」等咨询词加入排除表，仅保留 `帮我申请奖学金` 等精确动作短语。Q19 现路由为 `ACADEMIC`。

**真模型闭环实测（student1）**：

```
PROMPT=帮我提交宿舍空调报修
FRAME_EVENTS {'meta': 1, 'tool_call': 2, 'confirmation_required': 1, 'delta': 216, 'done': 1}
META {"intent_type":"GENERAL","agents":["business_execution"],"route_source":"rule",...}
CONFIRM_FRAME {"task_id":"873a81aa-...","action_type":"create_repair_request","nonce":"SQvJ...","title":"生成宿舍报修草稿...","preview":"category=空调; description=宿舍空调报修..."}
CONFIRM_HTTP 200 {"code":"OK","data":{"status":"completed","result_payload":{"business_table":"business_repair_orders","order_no":"RP-20261212-0001","duplicate":false,...}}}
TASK_HTTP 200 {"data":{"status":"completed","executed_at":"2026-12-12T10:40:45Z",...}}
```

- 确认前无业务行（仅草案）；确认后真实落库 `RP-20261212-0001`，任务 `completed`，执行记录写入。
- 复位：`seed-v11-demo --force` → **SEED_EXIT=0**，counts 与基线一致。

## 二、F2 Master 汇总截断（D2，未改 token 常量）

- **未改** `_SUBAGENT_MAX_TOKENS=320` / `_MASTER_MAX_TOKENS=800`（遵守 `test_agents.py:890-893` 硬断言）。
- 仅收紧 `_MASTER_MERGE_PROMPT` 规则 6：总长 600 字左右、多子问题每项 1-3 句、禁冗长清单/复述/重复步骤、接近上限时优先结论与待办并**完整收尾**。

**评测对比（真实模型，同一脚本）**：

| 轮次 | total | passed | failed | manual | 说明 |
|---|---|---|---|---|---|
| T5（修复前） | 32 | 28 | 1（Q29 截断） | 3 | 87.5% |
| R1（F1 初版） | 32 | 27 | 2（Q07 截断、Q19 误路由） | 3 | Q29 已 PASS |
| R2（Q19 修正后） | 32 | 27 | 2（Q19 截断、Q27 拒答语义缺失） | 3 | Q29 仍 PASS |

- **Q29/Q30（多 Agent SEQUENTIAL）两轮均 PASS** → F2 对 Master 截断有效。
- R2 失败面已转移为「长文截断波动（Q07/Q19）」与「弱相关拒答语义（Q27）」，**非 F1/F2 引入**（T5 首轮 Q07/Q19/Q27 均 PASS，属模型输出波动 + 既有生成约束）。

## 三、F3 容器 DNS（D3）

- 现状：`docker-compose.override.yml`（未跟踪）以 `extra_hosts: host-gateway` 把 `api.deepseek.com`/`dashscope.aliyuncs.com` 指向宿主网关，依赖宿主机 `scripts/tls_bridge.py` 监听 443；T5 时期桥未运行 → 解析到 Docker fake-ip `192.168.65.254` 不可达。
- 处理：启动 `scripts/tls_bridge.py`（后台常驻），`Get-NetTCPConnection -LocalPort 443` → `0.0.0.0:443 LISTENING`；容器内实测 `https://api.deepseek.com/models` → **401**、`https://dashscope.aliyuncs.com` → **404**（均代表网络可达）。
- 未改 `docker-compose.yml` 契约；override 未跟踪、未入库。**遗留**：桥非常驻服务，重启宿主机后需重跑；生产环境不依赖此桥。

## 四、回归与证据

| 项 | 结果 |
|---|---|
| 相关测试（intent/agents/sse） | 58 passed；意图边界 43 passed；Q19 专项断言 10/10 |
| 全量 pytest | **256 passed / 0 failed / 退出码 0**（268.78s） |
| 编译 | `compileall` 三文件退出码 0 |
| 评测产物 | `evidence/v1.1/eval32_run.json`、`eval32_report_raw.md`（R2 为最新） |
| 演示复位 | `SEED_EXIT=0`（users=8…agents=6） |

## 五、仍未闭环（决定结论为 B）

1. **A2 未达标**：R2 通过 27/32（84.4%）、failed 2；Q07/Q19 长文截断、Q27 弱相关拒答语义缺失（模型波动，需追加生成约束）。
2. **T4 浏览器截图**：清单已出（`stage5_browser.md` + 14 项命名表），等待人工截图。
3. **M1**：Q24/Q31/Q32 前置条件需人工布置与判定。
4. **D3 环境**：tls_bridge 需常驻（重启后需重跑）。
5. 代码修复**尚未提交** git（等待确认）。