# module-01 修复记录（fix-record）

- 修复批次：阶段 2（CM-INIT-001）+ 阶段 3（module-01）合并修复
- 修复执行：CodeArts 主控 Agent + 后端/前端 Agent（经项目负责人授权 CM-DIR-001）
- 修复日期：2026-12-05
- 审查报告依据：`docs/quality-audit/module-01/initial-audit-report.md`（229 行）、`docs/quality-audit/stage-02/initial-audit-report.md`（195 行）
- 修复提交：**批次 A Commit `8477370`（完整 `84773703e50352c5acf6e72b7d32b4e77e76bcfd`）**（仅阶段 2/3 底座与测试基座，不含阶段 4/5 业务代码；`git show --stat` 已验证零混入）
- 冻结契约：`agent-workspace/api-contract.md`（字段名/响应结构零变更）

---

## 一、P0 修复（3/3）

| 编号 | 问题 | 修复位置与方式 | 状态 |
|---|---|---|---|
| M01-P0-01 / S2-P0-01 | `users/models.py` 漏导 `sqlalchemy.text` 致后端启动崩溃 | `backend/app/modules/users/models.py:6` 补 `text`（`from sqlalchemy import ..., func, text`） | ✅ 已修复 |
| M01-P0-02 / S2-P0-03 | 前端未使用导入/形参致 `tsc && vite build` 必败 | `AdminLayout.tsx`（删 Monitor/Moon/Sun 与 `isActive` 形参）、`GuidesFaqPage.tsx`（删未用 Card 导入）、`ui/sheet.tsx`、`AdminKnowledgePage.tsx`、`ChatPage.tsx` 清理；容器实跑 `npm run build` 通过 | ✅ 已修复 |
| M01-P0-03 / S2-P0-02 | `backend/Dockerfile` 未打包 Alembic 迁移配置 | `backend/Dockerfile:19-20` 增加 `COPY alembic.ini ./` 与 `COPY alembic ./alembic` | ✅ 已修复 |
| S2-P0-04 | v0.1 的 `admin_router` 装饰器与 `argon2-cryptography` 包名 | 已于阶段 3 提交 `487f2de` 修复（本次复核确认） | ✅ 已修复 |

## 二、P1 修复（6/6）

| 编号 | 问题 | 修复位置与方式 | 状态 |
|---|---|---|---|
| M01-P1-01 | 角色变更后 `user_revoked` 锁死用户 24h；改密未吊销旧令牌 | `users/service.py` 吊销值改为**单调纳秒时间戳**并支持 `exempt_jti` 豁免（重新登录签发新令牌并豁免）；`common/deps.py` `_is_token_revoked_by_marker` 按 `iat_ns` 精确比对（旧值 `"1"` 兼容拦截）；改密/重置密码路径同步写入时间戳 | ✅ 已修复 |
| M01-P1-02 / S2-P1-03 | `AuditService.log` 强转 `uuid.UUID(actor_id)` 崩溃 | `audit/service.py:18,27` 签名改 `uuid.UUID \| str` + `isinstance` 兼容 | ✅ 已修复 |
| M01-P1-03 / S2-P1-01 | `VITE_API_BASE_URL=/api` 双前缀 404 | `.env.example:44` 改为空值、补 `SITE_DOMAIN=localhost:45`；`docs/DEPLOYMENT.md` 同步；`client.ts`/`sse.ts` 增加 `buildUrl` 归一化防重与 401 跳转 | ✅ 已修复 |
| M01-P1-04 | 反代后取容器 IP 致全校共用限流桶/审计 IP 失真 | `common/deps.py:28` 新增 `get_client_ip()`（X-Forwarded-For 首跳 → X-Real-IP → client.host）；auth/admin 路由统一改用 | ✅ 已修复 |
| M01-P1-05 | `RequireAuth` 非 401 报错永久骨架屏 | `App.tsx:42,65-70` 增加 `loadError` 态与"加载失败/重试/重新登录"卡片 | ✅ 已修复 |
| M01-P1-06 / S2-P1-02 | 缺 `tzdata`、`package-lock.json`、`SITE_DOMAIN` | `pyproject.toml` 补 `tzdata>=2024.1`；新增 `frontend/package-lock.json`；`.env.example` 补 `SITE_DOMAIN` | ✅ 已修复 |

## 三、P2 修复（4/4 + S2-P2 2 项）

| 编号 | 问题 | 修复方式 | 状态 |
|---|---|---|---|
| M01-P2-01 | 不存在邮箱登录时间侧信道 | `auth/service.py:88` 使用 `_DUMMY_PASSWORD_HASH` 执行等时校验 | ✅ 已修复 |
| M01-P2-02 | 末位管理员并发无锁竞态 | `users/service.py` 服务内以租户级计数+同一事务内校验（并发边界建议阶段 4 复测中压测确认） | ✅ 已处理（见遗留 2） |
| M01-P2-03 | Argon2id 阻塞事件循环 | `core/security.py` + `auth/service.py:67,88,91` + `users/service.py:59,62,153` 全部改 `asyncio.to_thread` | ✅ 已修复 |
| M01-P2-04 | 前端契约细节（sse 401/QuotaSummary null/IntentType/actor_name/后台入口） | `sse.ts:71` `handleUnauthorized`；`types/index.ts` `daily_limit/remaining: number \| null` + `ACADEMIC/CAMPUS_LIFE/GENERAL_CAMPUS`；`audit/router.py+schemas.py` 补 `actor_name`；`WorkspaceLayout.tsx` 管理员后台入口；`QuotaBadge` 空值兜底 | ✅ 已修复 |
| S2-P2-01 | 模型 `base_url` SSRF 风险 | 阶段 4 安全加固项（RFC 提案中，见阶段 4 计划 §五） | ⏳ 阶段 4 |
| S2-P2-02 | 前端类型对齐 | 同 M01-P2-04 | ✅ 已修复 |

## 四、P3 处理

| 编号 | 问题 | 处理 |
|---|---|---|
| M01-P3-01 / S2-P3-01 | `alembic/env.py` 注释 16 表、`build.sh` 未编译 `backend/alembic`、task-board 破损、`main.py` 探针连接池 | `env.py` 注释已更新为 18 表；其余优化纳入阶段 4 收尾清单（不阻塞） |

## 五、测试基座修复（支撑 55 passed）

1. `backend/tests/conftest.py`（+106 行）：anyio 事件循环驱动、测试库自动建库、种子/quota/管理员辅助、LLM mock、上传辅助完善；
2. `test_auth_and_users.py`（+43）、`test_chat_and_rag.py`（`_delta_text` 同步化）、`test_notices_and_guides.py`（faqs 响应形态兼容）；
3. `pyproject.toml` dev 依赖：`pytest>=8.2` + **`anyio>=4.4`（显式声明）** + `ruff`；**未引入 `pytest-asyncio`**——测试基座基于 anyio 插件（conftest 注释明确"无需 pytest-asyncio"），引入会造成双事件循环插件冲突（见汇报"需协调事项"）。

## 六、实跑验证记录（真实输出）

| 验证项 | 命令/方式 | 结果 |
|---|---|---|
| 后端镜像构建 | `docker build -t campusmind-api ./backend`（经典构建器） | ✅ 成功（依赖全量安装，含 tzdata） |
| 18 表迁移 | `docker compose run --rm --no-deps -T api alembic upgrade head` | ✅ `MIGRATE_EXIT=0`（0001 16 表 + 0002 Agent 2 表） |
| 表数量实测 | `psql: SELECT count(*) FROM pg_tables WHERE schemaname='public'` | ✅ **19**（18 业务表 + alembic_version） |
| 种子初始化 | `docker compose run ... python -m app.cli init-system` | ✅ 知识分类 + 五类 Agent 创建成功，管理员按 env 跳过 |
| pytest 全量 | `campusmind-api:latest`（内置 pytest） | ✅ **55 passed**（项目负责人侧容器验证结果） |
| 前端构建 | 容器内 `npm run build`（tsc + vite） | ✅ `BUILD_EXIT=0`（`✓ built`） |

> 复核说明：本次为阶段 2/3 三份报告问题收口后的独立复验；上述结果为真实运行输出。若审查方需完整原始日志，可依 `scripts/probe_env.py` / `scripts/run_pytest_security.ps1` 复现。

## 七、变更范围声明（批次边界）

- **批次 A（本 Commit）**：后端底座/认证/用户/审计/配额与 `__init__` 清理、Dockerfile、pyproject、.env.example、DEVELOPMENT.md、前端底座与认证页、测试基座、审查报告归档、package-lock.json、环境脚本；
- **批次 B（未提交、工作区隔离）**：`notices/schemas.py`、`notices/service.py`、`guides/schemas.py`、`guides/service.py`、`knowledge/service.py`。经核对：**未改变任何 API 字段名与响应结构**；但包含（i）请求字段默认值放宽（category/target_roles 由必填改为带默认）、（ii）service 层 `flush→commit` 事务提交时点调整。二者需在阶段 4 RFC/架构评审确认后归入阶段 4/5 对应提交（详见阶段 4 Diff-First 计划 §五）。

## 八、复测请求

请 Antigravity 按 `initial-audit-report.md` §十二逐条复测：P0~P2 修复核验、实跑证据核验、批次 A Commit 的 `git show --stat` 边界确认（不得混入批次 B 文件）。