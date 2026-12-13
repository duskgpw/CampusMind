# T1 运行证据与基线核验

> 审计角色：第二轮独立交叉审计 · 运行证据审计员（T1）。
> 取证时间：2026-12-12 23:20–23:40（Asia/Shanghai）。
> 取证方式：只读审计 + 容器内实跑；未修改 backend/frontend/docs/配置/数据库业务数据，未发起任何真实外部模型调用。
> 结论标注口径：**【运行证据】**=本轮实测；**【代码证据】**=静态阅读源码/配置；**【推测】**=无直接实测支撑的推断。

## 基线（提交/工作区/环境）

| 项 | 实测值 | 来源 |
| --- | --- | --- |
| `git rev-parse HEAD` | `328a77f8d6b5de29ec6b8a1a39a77b344b589d07` | 【运行证据】 |
| 任务书声明的 HEAD | `a990364`（`git log` 中为 HEAD 的父提交：`328a77f docs(audit): 第一阶段项目现状盘点基线（5 份文档）` → `a990364 fix(v1.1): … 261 passed`） | 【运行证据】`git log --oneline -5` |
| `git status --short`（取证前） | 空（工作区干净） | 【运行证据】 |
| `git status --short`（取证后） | `?? evidence/12-cross-audit/`（仅审计产物目录，审计中途由团队创建；本报告为其中唯一由 T1 写入的文件） | 【运行证据】 |
| 宿主 Python | `Python 3.12.6`；宿主未安装 pytest（`No module named pytest`），故测试全部在容器内执行 | 【运行证据】 |
| 容器内 pytest | `pytest 9.2.0`（api 容器，`/app`） | 【运行证据】 |
| 容器内关键依赖 | anyio 4.16.0 / httpx 0.29.0 / SQLAlchemy 2.1.10 / uvicorn 0.55.0 | 【运行证据】 |
| 容器状态 | `campusmind-api` Up 30 minutes (healthy)；`campusmind-worker` Up 3 hours；`campusmind-postgres` Up 11 hours (healthy)；`campusmind-redis` Up 11 hours (healthy) | 【运行证据】`docker ps` |
| 数据库 | PG 容器 `campusmind-postgres`，库 `campusmind`，用户 `campusmind`；测试库 `campusmind_test`（conftest 自动创建/重建），Redis 测试用 db15 | 【运行证据】`docker-compose.yml` + `backend/tests/conftest.py` L34-38 |

> 基线偏差说明：任务书要求"按当前代码实测"，本轮以实际 HEAD `328a77f` 为准；该提交仅在 `a990364` 之上追加了 5 份审计文档，`backend/`、`frontend/`、`scripts/` 代码内容与 `a990364` 一致（【运行证据】`git log` 提交说明 + 工作区无差异）。

## 一、后端测试实测

### 命令（原样）

```bash
docker exec -e TEST_DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@postgres:5432/campusmind_test \
  -e TEST_REDIS_URL=redis://redis:6379/15 \
  campusmind-api python -m pytest -q --tb=short
```

### 原始输出摘要（原样摘录）

```text
........................................................................ [ 27%]
........................................................................ [ 55%]
........................................................................ [ 82%]
.............................................                            [100%]
=============================== warnings summary ===============================
../usr/local/lib/python3.12/site-packages/fitz/__init__.py:17
  /usr/local/lib/python3.12/site-packages/fitz/__init__.py:17: FutureWarning: The `fitz` API is deprecated and will be removed in future. Use `import pymupdf` instead.

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
261 passed, 1 warning in 284.26s (0:04:44)
EXIT_CODE=0
```

| 指标 | 实测值 |
| --- | --- |
| 通过 | **261** |
| 失败 | **0** |
| 错误/跳过 | 0 / 0 |
| 警告 | 1（仅 PyMuPDF `fitz` 弃用 FutureWarning，与本次代码无关） |
| 耗时 | 284.26 s（4 分 44 秒） |
| 退出码 | **0** |
| 失败用例 | 无 |

### 测试静态口径（当前代码）

```text
backend/tests/test_*.py 文件数：27
grep -c "def test_" backend/tests/*.py 合计：234
pytest 收集并执行：261（差额 27 由参数化/循环展开，属正常）
```

- 【运行证据】测试库由 `conftest.py` 的 `setup_database` 每会话 `DROP SCHEMA public CASCADE` 后 `create_all` 重建，Redis 每用例 `flushdb`，LLM 三个契约方法默认 monkeypatch 为零网络 mock（`conftest.py` L304-469）；主备容灾/embeddings 分批使用本地 uvicorn mock server（127.0.0.1:8931，L475-561）。**本轮测试不产生外部模型费用**。
- 结论：**【运行证据】当前代码后端全量测试 261 passed / 0 failed / exit 0**。

## 二、前端构建实测

### 命令（原样）

```bash
cd frontend && npm run build        # package.json: "build": "tsc && vite build"
```

- `node_modules` 已存在（未执行 `npm ci`）。构建副作用仅重写 gitignore 的 `dist/`，`git status` 未出现前端改动。

### 原始输出摘要（原样摘录，尾部）

```text
> campusmind-frontend@0.1.0 build
> tsc && vite build

The CJS build of Vite's Node API is deprecated. ...
vite v5.4.21 building for production...
transforming...
✓ 2035 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                                      1.14 kB │ gzip:   0.76 kB
dist/assets/index-*.css                             43.25 kB │ gzip:   8.16 kB
...
dist/assets/index-*.js                             381.62 kB │ gzip: 121.50 kB
✓ built in 6.99s
EXIT_CODE=0
```

| 指标 | 实测值 |
| --- | --- |
| 退出码 | **0** |
| tsc 错误数 | **0**（`tsc` 无任何报错输出，随后 vite 正常进入构建） |
| 构建结果 | 成功，2035 modules，产物写入 `frontend/dist/`，vite 构建耗时 6.99 s |
| 警告 | Vite CJS Node API 弃用提示（非阻塞） |

- 结论：**【运行证据】前端 `npm run build`（tsc && vite build）本轮复跑通过，退出码 0，无 TypeScript 错误**。前端仍无自动化单元测试（package.json 无 vitest/jest 依赖与 test 脚本）。

## 三、运行环境快照（只读）

### 3.1 健康接口

```bash
curl -s -m 10 http://localhost:8000/api/v1/health
```

```json
{"status":"healthy","db":"up","redis":"up"}
```

【运行证据】路径与响应结构见 `backend/app/main.py` L170-178（`/api/v1/health`）。

### 3.2 迁移版本与表

```bash
docker exec campusmind-postgres psql -U campusmind -d campusmind \
  -c "SELECT version_num FROM alembic_version;" -c "\dt"
```

```text
 version_num
-------------
 0005

... 共 38 行关系（List of relations: 38 rows）：
agent_execution_records, agent_registry, agent_run_logs, ai_model_configs, ai_usage_logs,
alembic_version, audit_logs, business_applications, business_assignment_submissions,
business_assignments, business_notification_recipients, business_notifications,
business_repair_orders, conversations, faqs, knowledge_categories, knowledge_chunks,
knowledge_documents, messages, notices, personal_documents, personal_knowledge_chunks,
personal_memories, personal_preferences, personal_profiles, personal_schedules,
personal_tasks, quota_policies, role_applications, service_guides, service_requests,
sim_classes, sim_course_enrollments, sim_courses, sim_exams, sim_grades, tenants, users
```

- 【运行证据】alembic 版本 **0005**（`0005_agent_execution_action_type_width.py`，为 `backend/alembic/versions/` 中 0001–0005 的最高版本，即 head）。
- 【运行证据】v1.1 新增表均存在：`personal_*`（documents/knowledge_chunks/memories/preferences/profiles/schedules/tasks）、`sim_*`（classes/course_enrollments/courses/exams/grades）、`business_*`、`agent_execution_records`、`agent_run_logs`、`agent_registry`。
- 说明：`\dt` 共 38 行 = 37 张业务表 + `alembic_version` 元数据表（【代码证据】`backend/alembic/versions` + 表清单）。

### 3.3 模型配置（不含任何密钥字段）

```sql
SELECT model_type, priority_role, count(*) FROM ai_model_configs GROUP BY 1,2 ORDER BY 1,2;
```

```text
 model_type | priority_role | count
------------+---------------+-------
 CHAT       | BACKUP        |     1
 CHAT       | PRIMARY       |     1
 EMBEDDING  | PRIMARY       |     1
```

- 【运行证据】共 3 条配置：CHAT PRIMARY ×1、CHAT BACKUP ×1、EMBEDDING PRIMARY ×1；无 `DISABLED` 记录。仅查询 `model_type/priority_role/count`，未读取 `encrypted_api_key`/`api_key_preview` 等字段。
- 【运行证据】`ai_usage_logs` 近三日按 provider/model/status 汇总（不含正文）：2026-12-12 openai_compatible/deepseek-chat SUCCESS 989、text-embedding-v3 SUCCESS 422、FAILED 11；deepseek 备用 SUCCESS 2 / FAILED 9。说明配置的模型上游在近期确有真实调用活动（【推测】即真实 Key 当前可用），但本轮审计未主动发起任何模型请求。

### 3.4 知识库状态

```sql
SELECT count(*) docs, count(*) FILTER (WHERE processing_status='READY') ready,
       count(*) FILTER (WHERE processing_status<>'READY') not_ready FROM knowledge_documents;
SELECT processing_status, count(*) FROM knowledge_documents GROUP BY 1 ORDER BY 2 DESC;
SELECT effective_status, count(*) FROM knowledge_documents GROUP BY 1 ORDER BY 2 DESC;
SELECT count(*) FROM knowledge_chunks;
```

```text
 docs | ready | not_ready
------+-------+-----------
   36 |    36 |         0

 processing_status | count
-------------------+-------
 READY             |    36

 effective_status | count
------------------+-------
 ACTIVE            |    36

 chunks
--------
    713
```

其他只读计数：tenants 1、users 11、conversations 804。

- 【运行证据】36 篇文档全部 READY / ACTIVE，713 个 chunks，无处理中/失败文档。

## 四、32 题评测与历史证据核对

### 4.1 脚本与运行条件

- 【代码证据】`scripts/eval_32_questions.py` 非 dry-run 分支流程：`POST /api/v1/auth/login`（管理员账号）→ `POST /api/v1/conversations` → 逐题 `POST /api/v1/conversations/{id}/messages`（`stream=false`），`return 0 if failed == 0 else 1`（L530-586）。
- 【运行证据】`python scripts/eval_32_questions.py --dry-run` 执行成功，输出：

```text
[dry-run] 目标后端：http://localhost:8000
[dry-run] 将执行 32 题，不发起任何网络请求
[dry-run] 接口：POST /api/v1/auth/login → POST /api/v1/conversations → POST /api/v1/conversations/{id}/messages (stream=false)
...
```

- 【运行证据】3 条模型配置处于启用角色（PRIMARY/BACKUP），`ai_usage_logs` 显示 2026-12-12 有 989 次真实 deepseek-chat SUCCESS 调用，**说明真实跑 32 题会产生真实外部模型调用与费用**。

### 4.2 本轮结论：**未运行（阻塞：未获真实模型调用费用/预算授权）**

- 依任务硬性约束"不得调用真实外部模型产生不可控费用"，本轮**未执行** 32 题正式评测（仅 dry-run）。
- 因此本报告**不引用任何旧数字作为本轮结果**。

### 4.3 历史证据核对（仅作为历史文件事实，不作为本轮结论）

```text
evidence/08-testing-reports/stage7_eval_32_r2.json:
  generated_at = "2026-12-10 13:10:01"
  base_url     = "http://localhost:8000"
  total = 32, passed = 29, failed = 0
  items ok: true=29, false=0, null=3（Q24、Q31、Q32，均标记"需人工判定"+前置条件）
```

- 【运行证据】该 JSON 生成于 2026-12-10，早于当前 HEAD `328a77f`/`a990364` 的取证时间（2026-12-12），**不能代表当前代码本轮结果**。
- 【代码证据】脚本判定口径（L500-520 附近）：题型一~五需回复非空且 citation_count>0；题型六需命中拒答关键词且无引用；题型七需拦截语义；Q31/Q32（及 Q24 带前置条件）`ok=None` 待人工。历史 JSON 的 `passed=29` 只统计 `ok is True`，`failed=0` 只统计 `ok is False`，即 3 题是"待人工判定"而非"通过"——第一轮 PROJECT_AUDIT 表述"3 专项通过（Q24/Q31/Q32）"与 JSON 字段语义不完全一致（应为"待人工判定"，据脚本注释）。【推测】这 3 题可能另有专项手工记录支撑，但本轮未见对应证据文件。

## 五、本轮已验证事实 / 未验证 / 阻塞

### 已验证事实【运行证据】

1. 容器编排齐全且健康：api(healthy)/worker/postgres(healthy)/redis(healthy)。
2. 后端全量 pytest（容器内、测试库 `campusmind_test` + Redis db15）：**261 passed / 0 failed，1 warning，284.26s，退出码 0**，无失败用例。
3. 前端 `npm run build`（tsc && vite build）：**退出码 0，tsc 0 错误，2035 modules，6.99s**。
4. `/api/v1/health`：`{"status":"healthy","db":"up","redis":"up"}`。
5. Alembic head = **0005**；v1.1 新增表（personal_* / sim_* / business_* / agent_run_logs 等）存在；共 37 业务表 + alembic_version。
6. 模型配置 3 条（CHAT PRIMARY / CHAT BACKUP / EMBEDDING PRIMARY），无 DISABLED。
7. 知识库 36 篇文档全部 READY/ACTIVE，713 chunks。
8. `scripts/eval_32_questions.py --dry-run` 可执行，正式跑需真实模型调用。

### 未验证项

1. 32 题真实模型评测（本轮未跑；历史 JSON 为 2026-12-10 旧证据）。
2. 真实外部模型/Embedding 端到端质量（未主动调用；仅从 `ai_usage_logs` 推断配置近期可用）。
3. Playwright 三态 E2E、`h06_expired_check.py`、`dynamic_control_check.py`、`e2e_up/down.ps1` 等脚本（本轮未执行）。
4. 前端运行时行为/响应式/浏览器实测（仅构建通过）。
5. 前端自动化单元测试（不存在）。
6. 高并发/压测、真实 HTTPS 握手（未执行）。
7. 主备容灾真实异构 Backup Key（Q32）——从用量日志看 BACKUP provider=deepseek 有 SUCCESS(is_fallback=t) 2 次，但本轮未验证其是否与主模型异构。

### 阻塞项

1. **32 题评测**：缺真实模型调用预算/授权（硬性约束禁止产生不可控费用）。
2. 依赖真实外部服务的评测均未授权执行。

## 六、对第一轮测试类结论的交叉判定

| # | 第一轮结论（出处） | 本轮证据 | 判定 |
| --- | --- | --- | --- |
| 1 | 后端全量 `137 passed / 0 failed`、退出码 0（PROJECT_AUDIT L100、V1.1_INDEPENDENT_REVIEW_DIFF L15-19，基线 a0bed5e/4dab9b5） | 【运行证据】当前 HEAD 实测 261 passed / 0 failed / exit 0（284.26s） | **基线成立（历史）但数字已过时**；当前代码为 261 passed，"137"不能用于当前版本 |
| 2 | "11 个测试文件、128 个 `def test_*`、含参数化 137 用例"（PROJECT_AUDIT L69、REVIEW L17） | 【运行证据】当前 27 个 `test_*.py`、234 个 `def test_*`、收集 261 用例 | **对 a0bed5e 成立、对当前代码不成立**（V1.1 新增 16 个测试文件后口径失效，第一轮引用了过时静态口径） |
| 3 | "前端 `npm run build` 未复跑"（PROJECT_AUDIT L102、REVIEW L21） | 【运行证据】本轮复跑 `npm run build`：退出码 0，tsc 0 错误，vite 6.99s，2035 modules | **第一轮"未验证"标注正确；本轮已补充为通过**（build 成立） |
| 4 | "32 题：29 自动通过 / 0 失败 / 3 专项通过，有效 32/32"（PROJECT_AUDIT L101、05 文档 L48） | 【运行证据】历史 JSON 为 `generated_at=2026-12-10`、passed=29、failed=0、ok=None 3（Q24/Q31/Q32）；本轮未复跑 | **待验证（不可作为当前结果）**；且"3 专项通过"与 JSON 的 `ok=null`（待人工）语义不符，第一轮表述需修正 |
| 5 | "37 表迁移 head"（05 文档 L48） | 【运行证据】`\dt` 38 行 = 37 业务表 + `alembic_version`；version_num=0005 为最新迁移 | **成立**（口径需注明含 alembic_version 共 38 关系） |
| 6 | "36 文档全 READY"（05 文档 L48） | 【运行证据】36 篇全部 READY、ACTIVE；713 chunks | **成立** |
| 7 | "无 P0/P1 阻断"（05 文档 L48，依据 261 passed/0 failed） | 【运行证据】仅证明测试与构建通过；功能/安全/性能缺陷需静态审计与专项运行验证 | **待验证**：测试通过不等价于"无 P0/P1 阻断"，该推断超出运行证据范围（【推测】） |
| 8 | "回话双气泡/tool_call 合并显示及配额 500 已修复（261 passed）"（a990364 提交说明） | 【运行证据】261 passed 与提交说明一致；但双气泡/前端交互未做浏览器复跑 | **回归测试成立；UI 行为待验证** |
| 9 | Playwright 三态 E2E、真实模型/HTTPS/移动端未执行（REVIEW L21） | 本轮同样未执行 | **维持"未验证"** |
| 10 | 前端"无 Vitest/Jest 单元测试"（PROJECT_AUDIT L69/L102） | 【代码证据】`frontend/package.json` 无 vitest/jest 依赖与 test 脚本 | **成立** |

### 一句总结

【运行证据】当前 HEAD 后端 261 passed / 0 failed（exit 0）、前端 `npm run build` exit 0（tsc 0 错误）、健康/迁移/知识库/模型配置快照均正常；第一轮"137 passed / 128 def test_*"为旧基线口径，不能用于当前版本；最关键的未验证项是 **32 题真实模型评测（因费用授权阻塞未复跑）**，其次为真实 E2E/浏览器与容灾专项。