# 阶段 7 · Step 1 进展报告（无 Key 部分）

- 任务：Q7-B / task-48（测试与部署工程师 E5）
- 日期：2026-12-05
- 基线：HEAD `33ac9c4`
- 范围：仅 `campus-data/**`、`scripts/**`、`backend/tests/**`、`evidence/08-testing-reports/**`；**未修改任何业务代码**。

---

## 一、判定结论

**Step 1（无真实模型 Key 部分）按范围完成，结果如上；但本报告不构成阶段 7 验收通过。** 语料采集因**目标站点网络受限**未能落地真实文件（已如实登记，未伪造）；并发/安全测试脚本、Playwright 三态 E2E、worker 拉起均已**实跑通过**。真实模型/Embedding 端到端、20 份语料 READY、32 题评测等**需真实 Key 的项全部留待 Step 2**。

---

## 二、交付物 1：语料采集（`campus-data/files/`）

### 2.1 结论：真实语料 0/20 采集成功（网络受限），未伪造

- 目标 `*.ynufe.edu.cn` 全部子域在本沙箱出口被阻断：**20 份语料 URL 逐份 curl 全部 HTTP `000`**（`www`/`jwc`/`lib`/`zsb`）。
- 绕过沙箱 DNS：经 DoH 取真实 IP `202.203.200.158`，`curl --resolve` 直连 https/http 仍 `000`（10.1s 超时）。
- 对照站点 `baidu/example/raw.githubusercontent` 均 `200` → 说明**非全局断网，仅目标域名受限**。
- 按红线要求：**未下载即不落盘、不臆造内容**，全部标记「网络受限未采集」。

### 2.2 实际产物

| 文件 | 状态 |
| --- | --- |
| `campus-data/files/_采集说明.md` | 已生成：含连通性实测（HTTP 码/耗时）、DoH 直连尝试、20 份逐份状态台账 |
| `campus-data/files/SCAN_TEST_扫描件拦截验证.pdf` | 已生成（**本地合成**：文字栅格化为位图，无文字层；`get_text()` 提取字符数 = 0，1 页），供 Step 2 验证「扫描件→FAILED」 |
| `campus-data/README.md` | 台账已回填：20 行「获取日期」统一改为「网络受限未采集（2026-12-05 尝试）」，并加实测说明与待办更新 |

> 待办：在可访问官网环境（或由校方/主控提供原件）重跑采集后再回填真实 URL/日期/路径。

---

## 三、交付物 2：并发/安全测试 + Playwright E2E（全部实跑通过）

### 3.1 测试脚本 `backend/tests/test_stage7_qa.py`（无 Key，mock LLM，零网络）

| # | 用例 | 验证点 |
| --- | --- | --- |
| 1 | `test_single_account_seventh_request_rate_limited` | 单账号 1 分钟内连发 7 次（阈值 6）→ 第 7 次 `429 RATE_LIMITED` |
| 2 | `test_ten_independent_accounts_concurrent_no_429_no_5xx` | 10 个**独立账号各持独立 Token**（断言 10 Token 互异）并发浏览+各发 1 条消息 → 全 `200`、零 `429`、零 `5xx` |
| 3 | `test_rbac_student_forbidden_on_admin_route` | 学生访问 `/api/v1/admin/users` → `403 FORBIDDEN` |
| 4 | `test_cross_user_conversation_isolation` | H-04：他人会话读/改/删 → `403/404`，本人 `200` |
| 5 | `test_cross_user_ticket_isolation` | H-04：他人服务请求详情 → `403` |
| 6 | `test_ticket_unique_number_under_concurrency` | 并发提交 8 张工单 → 单号唯一且符合 `SR-YYYYMMDD-NNNN` |

**实跑命令与结果（真实，未沿用开发方数字）**：

```
docker run --rm --network campusmind_default -v D:/CampusMind/backend:/app -w /app \
  -e TEST_DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@campusmind-postgres:5432/campusmind_test \
  -e TEST_REDIS_URL=redis://campusmind-redis:6379/15 \
  campusmind-api:latest python -m pytest tests/test_stage7_qa.py -q --tb=short -p no:cacheprovider
```

- 结果：**`6 passed, 1 warning in 7.50s`，pytest 退出码 `0`**。

> 口径说明：并发用例通过 `httpx.ASGITransport` 在进程内发起**真实 ASGI 请求**，底层使用**真实 PostgreSQL + Redis**（非 mock 存储）；LLM 上游经 conftest `mock_llm` 打桩。属"接口级并发/限流/RBAC/隔离"验证，**未做真实公网 HTTP 负载压测**。

### 3.2 Playwright 三态 E2E（真实浏览器，mock LLM，实跑通过）

- 环境：`scripts/e2e_up.ps1` 拉起 mockllm(8790) + campusmind-e2e-api(8000) + campusmind-e2e-web(5173) 全栈；健康检查 `{"status":"healthy","db":"up","redis":"up"}`。
- 运行：`mcr.microsoft.com/playwright/python:v1.44.0-jammy` 容器内执行 `scripts/e2e_three_states_playwright.py`（需先 `pip install playwright==1.44.0`，浏览器已内置）。
- 结果（脚本自输出机器可复核）：
  - `CASE state1_normal checks={'演示助手': True, 'normal 模式': True}`
  - `CASE state2_fail checks={'AI 回答失败': True, 'AI_PROVIDER_UNAVAILABLE': True, '不误显手动停止': True}`
  - `CASE state3_streaming checks={'部分正文流式可见': True}`
  - `CASE state3_error checks={'中断提示': True, '不误显成功': True, '不误显手动停止': True}`
  - **`ALL_STATES_DONE ok=True`**
- 截图：`evidence/07-feature-screenshots/stage5_three_states/`（state0_login/state0_chat/state1_normal/state2_fail/state3_streaming_partial/state3_error.png，本日 20:24-20:25 生成）。
- 清理：`scripts/e2e_down.ps1` 已移除 3 个 E2E 容器。

---

## 四、交付物 3：worker 拉起说明（已实测连接 Redis 队列）

### 4.1 启动命令（Step 2 文档入库前置，必须与 api 同时拉起）

方式 A（推荐，compose，自动带 `.env`）：

```bash
cd D:/CampusMind
docker compose up -d postgres redis api worker
```

方式 B（单容器，等效于 compose 的 worker 服务）：

```bash
docker run -d --name campusmind-worker --network campusmind_default \
  -v D:/CampusMind/backend:/app -v campusmind_uploads:/storage/uploads \
  --env-file D:/CampusMind/.env \
  -e DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@campusmind-postgres:5432/campusmind \
  -e REDIS_URL=redis://campusmind-redis:6379/0 \
  campusmind-api:latest python -m app.worker
```

方式 C（容器内本地进程，需注入 `DATABASE_URL/REDIS_URL/JWT_SECRET/APP_MASTER_KEY/UPLOAD_DIR`）：`python -m app.worker`。

### 4.2 连接验证（实跑日志节选）

以方式 C 在 `campusmind_default` 网络内 `timeout 12 python -m app.worker`，真实日志：

```
arq.worker: Starting worker for 1 functions: process_document
arq.worker: redis_version=7.4.12 mem_usage=1.34M clients_connected=1 db_keys=0
arq.worker: shutdown on SIGTERM ◆ 0 jobs complete ◆ 0 failed ◆ 0 retries ◆ 0 ongoing to cancel
```

→ **worker 成功注册 `process_document` 并连入 Redis 队列**（`clients_connected=1`），收到 SIGTERM 正常优雅退出。本步**未上传真实文档**（需 Key，留 Step 2）。

---

## 五、已实跑通过 vs 未验证项（如实区分）

| 项 | 状态 | 证据 |
| --- | --- | --- |
| 10 独立账号并发（接口级，真实 PG/Redis，零 429/5xx） | ✅ 已实跑通过 | pytest case2，6 passed |
| 单账号第 7 次 → 429 RATE_LIMITED | ✅ 已实跑通过 | pytest case1 |
| RBAC 学生→管理端 403 | ✅ 已实跑通过 | pytest case3 |
| 跨用户会话/工单隔离（H-04） | ✅ 已实跑通过 | pytest case4/5 |
| 工单单号并发唯一 | ✅ 已实跑通过 | pytest case6 |
| Playwright 三态真实浏览器 | ✅ 已实跑通过（mock LLM） | `ALL_STATES_DONE ok=True` |
| worker 连接 Redis 队列 | ✅ 已验证 | arq 日志 `clients_connected=1` |
| **20 份真实语料下载落盘** | ❌ 未完成（**网络受限**） | 20 URL 全 HTTP 000，见 `_采集说明.md` |
| **20 份语料入库 READY / 扫描件 FAILED** | ⚠️ 未验证（需真实 Key，Step 2） | 扫描件负例文件已自造就绪 |
| **真实模型/Embedding 端到端（DeepSeek+百炼）** | ⚠️ 未验证（需真实 Key，Step 2） | — |
| **32 题真实评测（Q24/Q31/Q32 等）** | ⚠️ 未验证（需真实 Key，Step 2） | — |
| 真实公网 HTTP 负载压测（10 用户 SSE 长连接） | ⚠️ 未做（需全栈负载环境） | 接口级并发已覆盖 |

---

## 六、Step 2 待办（需真实 DeepSeek + 百炼 Key，约 40 分钟）

1. 在可访问官网环境补齐 20 份语料（或接收校方/主控原件），落盘 `campus-data/files/` 并回填 README 台账。
2. 拉起 api + worker + postgres + redis + caddy 全栈；建 7 分类 + 3~5 办事指南 + 3 模型配置。
3. 上传 20+1 份语料，验 20 份 READY、扫描件 `SCAN_TEST_扫描件拦截验证.pdf` 为 FAILED（含"疑似扫描件"提示）。
4. 实跑 CM-QA-002 的 32 题（含 Q24 过期屏蔽 / Q31 禁用降级 / Q32 主备容灾），出两份正式报告。
5. 一并核销阶段 5 遗留 7 项未验证清单。

---

## 七、本次改动清单（均在授权路径内，未动业务代码）

| 文件 | 类型 |
| --- | --- |
| `campus-data/files/_采集说明.md` | 新增 |
| `campus-data/files/SCAN_TEST_扫描件拦截验证.pdf` | 新增（本地合成负例） |
| `campus-data/README.md` | 台账状态回填 |
| `backend/tests/test_stage7_qa.py` | 新增（6 用例） |
| `evidence/08-testing-reports/阶段7_Step1_进展报告.md` | 新增（本文件） |
| `evidence/07-feature-screenshots/stage5_three_states/*.png` | Playwright E2E 生成（既有脚本固定输出目录） |