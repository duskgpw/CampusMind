# CampusMind 模块独立质量审查报告（module-01：阶段 3 用户系统与前后端基础）

## 一、审查基本信息

- **审查模块名称**：`module-01`——阶段 3 用户系统与前后端基础（`CM-INFRA-001`、`CM-INFRA-002`、`CM-INFRA-003`、`CM-CORE-001`、`CM-CORE-002`）
- **审查工具与角色**：Google Antigravity（独立软件质量审查专家，只读审查模式）
- **审查时间**：2026-12-04 21:20（Asia/Shanghai）
- **审查代码版本及 Commit ID**：
  - 分支：`main`
  - 审查前基线：`v0.1`（`347b2171852daf9c0a3d40fd0a20735976d1f79d`）
  - 本次审查目标版本：`b3dace9`（含后端提交 `487f2de8fbd84338b05df482ff98a09e3677d391`、前端提交 `fdbd5a4`、文档与自测提交 `b3dace9`）
- **对照依据**：
  - 《CampusMind 全流程开发操作手册 v1.1》第七章（第三阶段）及第十章补充（独立 AI 质量审查与复测机制）
  - 《最终 PRD v1.1（冻结版）》、`docs/database/01_数据库设计.md`、`docs/API/01_API接口规范.md`、`documentation/API_SPECIFICATION.md`
  - `evidence/03-agent-prompts/S3-阶段3任务说明.md`、`docs/quality-audit/module-01/development-summary.md`、`evidence/08-testing-reports/阶段3_模块自测报告.md`

---

## 二、审查范围

1. **S3-01 / CM-INFRA-001（数据库 18 表与种子 CLI）**：
   - `backend/app/modules/chat/agent_models.py`、`backend/app/models/__init__.py`、`backend/app/modules/users/models.py`
   - `backend/alembic/env.py`、`backend/alembic/versions/0001_initial_schema.py`、`backend/alembic/versions/0002_agent_registry_and_run_logs.py`
   - `backend/app/cli.py`、`backend/app/core/database.py`、`backend/Dockerfile`、`backend/pyproject.toml`
2. **S3-02 / CM-INFRA-002 + CM-CORE-001（安全底座与认证/用户/审计后端 API）**：
   - `backend/app/core/{config,security,redis,logging}.py`
   - `backend/app/common/{deps,rate_limit,schemas,exceptions}.py`
   - `backend/app/modules/auth/{router,service,schemas}.py`
   - `backend/app/modules/users/{router,admin_router,service,schemas,models}.py`
   - `backend/app/modules/audit/{router,service,schemas,models}.py`
3. **S3-03 / CM-INFRA-003 + CM-CORE-002（前端底座与认证/个人中心/管理端用户及审计页）**：
   - `frontend/src/App.tsx`、`frontend/src/api/{client,sse,auth,users,adminUsers}.ts`、`frontend/src/stores/authStore.ts`、`frontend/src/types/index.ts`
   - `frontend/src/components/layout/{WorkspaceLayout,AdminLayout}.tsx`、`frontend/src/components/shared/{SafeMarkdown,QuotaBadge}.tsx`
   - `frontend/src/pages/auth/{LoginPage,RegisterPage}.tsx`、`frontend/src/pages/workspace/ProfilePage.tsx`、`frontend/src/pages/admin/{AdminUsersPage,AdminAuditPage}.tsx`
4. **S3-04（模块自测报告真实性核查）**：`evidence/08-testing-reports/阶段3_模块自测报告.md`

---

## 三、审查环境与代码版本

- **环境实测**：Windows 本机（Python `3.12.6`、Node `v26.13.1`、Docker Engine `29.5.2`）。宿主机 Python 缺失 `fastapi`/`asyncpg`/`pytest` 等 14 个依赖，`frontend/node_modules` 未安装且无锁文件；审查时观测到 Docker 中 `campusmind-postgres`、`campusmind-redis` 处于 healthy，且有镜像构建容器正在运行（遵循手册第十章补充.10 第 11 条“不无协调同时操作”，保持纯只读审查，未改动工作区代码或运行容器）。
- **审查方法**：
  1. 全量 Python AST 作用域未定义标识符静态扫描（覆盖 `backend/` 全部 102 个 `.py` 文件）；
  2. 18 张表 ORM 模型与 Alembic `0001`+`0002` 迁移脚本的列级 AST 自动对账，并逐字段核对 `01_数据库设计.md` §3.17/§3.18；
  3. 前端全部 57 个 `.ts/.tsx` 文件的模块解析、未使用导入与形参扫描（对齐 `tsconfig.json` `strict + noUnusedLocals + noUnusedParameters`）；
  4. 认证/鉴权/会话吊销/RBAC/审计/限流链路的逐行路径推演与 Python 3.12 最小复现实测。

---

## 四、总体审查结论

- **审查结论**：**不通过（存在 P0 严重阻断问题与多项 P1 核心业务/安全缺陷，必须先修复并补齐动态测试后方可验收）**
- **肯定项（已核实完成质量较好的部分）**：
  1. 阶段 3 确已修复 `v0.1` 中 `users/admin_router.py` 未定义 `@router` 装饰器及 `pyproject.toml` 错误包名 `argon2-cryptography`；
  2. 18 张表表名、列名、类型、索引命名、外键 `ondelete` 策略在 ORM、`0001`+`0002` 迁移与数据库冻结文档三处 **100% 一致**，`cli.py` 五类业务 Agent 种子幂等逻辑完备；
  3. 注册强制 `role="STUDENT"`、禁止管理员禁用自己、重置密码不落库明文且置 `must_change_password=True`、跨租户访问返回 404、`test_Notice` 等越权防线与 S3-04 如实披露环境未验证项（未伪造测试通过）均符合手册规范。
- **阻断原因概述**：
  1. **后端仍无法启动（P0）**：`users/models.py:33` 调用 `text("false")` 却漏导 `sqlalchemy.text`，导入 `app.models` 即抛 `NameError`；
  2. **前端无法通过生产构建（P0）**：`AdminLayout.tsx`（及 `GuidesFaqPage.tsx`）含未使用导入/参数，在 `noUnusedLocals`/`noUnusedParameters` 下 `tsc && vite build` 必败；
  3. **生产容器无法跑迁移（P0）**：`backend/Dockerfile` 未拷贝 `alembic.ini` 与 `alembic/`；
  4. **角色变更锁死账号 24 小时（P1）**：`change_user_role` 写入 `user_revoked:{uid}="1"`（TTL 24h），而重新登录不清除该键且鉴权不比对签发时间 `iat`，导致任何被改角色的用户重新登录后仍连续 24 小时全接口 401 死循环；
  5. **审计服务参数类型崩溃（P1）**：`AuditService.log` 执行 `uuid.UUID(actor_id)`，当调用方传入 `UUID` 对象（配额、模型配置模块）时直接触发 500 `AttributeError`。

---

## 五、问题清单

| 编号 | 等级 | 归属任务 | 问题简述 | 文件路径与行号 |
|---|---|---|---|---|
| M01-P0-01 | **P0** | CM-INFRA-001 / CM-CORE-001 | `users/models.py` 未导入 `sqlalchemy.text`，所有后端入口导入即抛 `NameError` 崩溃 | `backend/app/modules/users/models.py:6,33` |
| M01-P0-02 | **P0** | CM-INFRA-003 | `AdminLayout.tsx` 存在 3 个未使用图标导入与 1 个未使用形参 `isActive`（另 `GuidesFaqPage.tsx` 2 个未使用导入），`npm run build` 必报 `TS6133` 失败 | `frontend/src/components/layout/AdminLayout.tsx:11-14,58`；`frontend/src/pages/workspace/GuidesFaqPage.tsx` |
| M01-P0-03 | **P0** | CM-INFRA-001 | `backend/Dockerfile` 未 `COPY alembic.ini` 与 `alembic/`，生产镜像内无法执行 18 表迁移 | `backend/Dockerfile:8-11` |
| M01-P1-01 | **P1** | CM-INFRA-002 / CM-CORE-001 | 管理员变更用户角色后写 `user_revoked:{uid}="1"` 且登录不清理/不判 `iat`，目标用户重登后 24h 内全接口 401 锁死；同时改密/重置密码未吊销旧会话 | `backend/app/modules/users/service.py:58,220,239,259-266`；`backend/app/common/deps.py:63-64`；`backend/app/modules/auth/service.py:100-104` |
| M01-P1-02 | **P1** | CM-INFRA-002 | `AuditService.log` 对 `actor_id` 调 `uuid.UUID(actor_id)` 不兼容 `UUID` 实例，导致配额与模型配置写操作必报 HTTP 500 | `backend/app/modules/audit/service.py:18,27`；`quotas/service.py:198`；`ai_gateway/service.py:106,146,172` |
| M01-P1-03 | **P1** | CM-INFRA-003 | `.env.example` `VITE_API_BASE_URL=/api` 与前端 `'/api/v1/...'` 拼接为 `/api/api/v1/...` 双前缀 | `.env.example:43`；`frontend/src/api/client.ts:3-4,51`；`frontend/src/api/sse.ts:62` |
| M01-P1-04 | **P1** | CM-INFRA-002 / CM-CORE-001 | 认证限流与审计 `_client_ip` 直接取 `request.client.host`，Caddy 反代后全站共享单一 10 次/分限流桶且审计 IP 失真 | `backend/app/modules/auth/router.py:29-30,45-47,72-74`；`users/admin_router.py:36-37` |
| M01-P1-05 | **P1** | CM-INFRA-003 / CM-CORE-002 | `RequireAuth` 在 `/users/me` 发生 5xx 或断网时吞掉异常且不设错误态，页面永久卡死在空白骨架屏 | `frontend/src/App.tsx:35-48` |
| M01-P1-06 | **P1** | CM-INFRA-001 / CM-INFRA-003 | 后端 `pyproject.toml` 缺 `tzdata`（Windows 导入 `quotas/service.py` 抛 `ZoneInfoNotFoundError`）；前端缺 `package-lock.json`；`.env.example` 缺 `SITE_DOMAIN` | `backend/pyproject.toml`；`frontend/`；`.env.example` |
| M01-P2-01 | **P2** | CM-CORE-001 | `authenticate_user` 在 `user is None` 时跳过 Argon2id 校验直接返回，存在 ~1ms vs ~100ms 邮箱枚举时间侧信道 | `backend/app/modules/auth/service.py:84-90` |
| M01-P2-02 | **P2** | CM-CORE-001 | `_count_active_admins` 未加 `FOR UPDATE` 行锁，两管理员并发自降或互禁可致活跃管理员归零 | `backend/app/modules/users/service.py:177-179,205-207,243-256` |
| M01-P2-03 | **P2** | CM-INFRA-002 | 同步 CPU 密集型 Argon2id（`hash_password`/`verify_password`）直接在 `async def` 中调用，并发登录/注册会阻塞事件循环 | `backend/app/core/security.py:31-42`；`auth/service.py:65,88`；`users/service.py:52,55,142,228` |
| M01-P2-04 | **P2** | CM-INFRA-003 / CM-CORE-002 | 前后端契约与体验细节：`sse.ts` 401 未清 token 跳登录；`QuotaSummary.daily_limit` 未允许 `null`；`IntentType` 缺 3 个意图；审计接口未返回前端所需的 `actor_name`；`WorkspaceLayout` 侧栏无管理员后台入口 | `frontend/src/api/sse.ts:69-80`；`types/index.ts:6-11,64`；`AdminAuditPage.tsx:22,100` + `backend/app/modules/audit/router.py`；`WorkspaceLayout.tsx:31-38` |
| M01-P3-01 | **P3** | 工程与文档 | `alembic/env.py:11` 注释仍写 16 表；`build.sh:7` 未编译检查 `backend/alembic`；`task-board.md:45` 表格行破损 | `backend/alembic/env.py:11`；`build.sh:7`；`agent-workspace/task-board.md:45` |

---

## 六、P0 / P1 / P2 / P3 问题分类统计

- **P0（严重问题，阻断启动/构建/迁移）**：**3 项**（`M01-P0-01` ~ `M01-P0-03`）
- **P1（高优先级，核心会话闭环/500 崩溃/生产限流/卡死骨架屏）**：**6 项**（`M01-P1-01` ~ `M01-P1-06`）
- **P2（一般问题，侧信道/并发锁/事件循环阻塞/契约细节）**：**4 项**（`M01-P2-01` ~ `M01-P2-04`）
- **P3（优化建议）**：**1 项**（`M01-P3-01`）

---

## 七、具体问题及修复建议

### 1. [M01-P0-01] `users/models.py` 漏导 `text` 致后端启动即崩溃（P0）
- **位置**：`backend/app/modules/users/models.py` 第 6 行、第 33 行
- **原因**：第 33 行 `server_default=text("false")` 使用了 `sqlalchemy.text`，但第 6 行仅导入了类型 `Text`。`compileall` 只做字节码编译，不会触发类定义体执行。
- **影响**：`app.main`、`app.cli`、`alembic/env.py`、`app.worker`、`tests/conftest.py` 均在启动导入 `app.models` 时立即抛出 `NameError: name 'text' is not defined`。
- **修复建议**：第 6 行补入 `text`：`from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, func, text`。

### 2. [M01-P0-02] 前端严格 TS 检查下存在未使用符号导致构建失败（P0）
- **位置**：
  1. `frontend/src/components/layout/AdminLayout.tsx` 第 11、12、14 行（`Monitor`, `Moon`, `Sun` 导入未使用）与第 58 行（`({ isActive }) => navLinkClass(false)` 参数 `isActive` 未使用）；
  2. `frontend/src/pages/workspace/GuidesFaqPage.tsx`（`Card`, `CardContent` 导入未使用）。
- **原因**：`tsconfig.json` 启用了 `"noUnusedLocals": true` 和 `"noUnusedParameters": true`。
- **影响**：执行 `npm run build`（`tsc && vite build`）必然因 `TS6133` 编译失败。
- **修复建议**：移除未使用导入，`AdminLayout.tsx:58` 改为 `className={() => navLinkClass(false)}`。

### 3. [M01-P0-03] `backend/Dockerfile` 未打包 Alembic 迁移配置与脚本（P0）
- **位置**：`backend/Dockerfile` 第 8–11 行
- **影响**：无源码卷挂载的容器镜像内缺少 `alembic.ini` 与 `alembic/`，无法执行 `alembic upgrade head`。
- **修复建议**：增加 `COPY alembic.ini ./` 与 `COPY alembic ./alembic`。

### 4. [M01-P1-01] 角色变更后 `user_revoked` 键锁死用户 24 小时，且改密/重置密码未吊销旧令牌（P1）
- **位置**：`backend/app/modules/users/service.py:58,220,239,259-266`；`backend/app/common/deps.py:63-64`；`backend/app/modules/auth/service.py:100-104`
- **原因**：`change_user_role` 写入 `user_revoked:{user_id} = "1"`（TTL 24h）；`deps.py` 无条件拦截该键下的一切请求；而用户重新 `/login` 既不删除该键，也不比较 JWT `iat` 与吊销时间。
- **影响**：
  1. 管理员修改任意用户角色后，该用户即使重新登录成功，在接下来 24 小时内访问任何接口均返回 `401 TOKEN_REVOKED`，前端陷入“登录→`/app`→401→`/login`”死循环；
  2. 用户修改密码或管理员重置密码后，此前签发的旧 JWT 在剩余有效期内依然有效。
- **修复建议**：
  - 将 `user_revoked:{user_id}` 存储值改为吊销时刻的 Unix 秒级/浮点时间戳 `revoked_at`（TTL 仍为 `ACCESS_TOKEN_EXPIRE_HOURS * 3600`）；
  - `create_access_token` 确保写入精确时间戳（或比较 `iat`），`deps.py` 中读取 `revoked_at` 后仅当 `token_iat <= float(revoked_at)` 时抛 `TokenRevokedError`（禁用账号本身已由第 73 行 `if user.status != "ACTIVE"` 实时拦截）；
  - 在 `reset_user_password` 与 `change_own_password` 中同步写入 `revoked_at`（若 `ProfilePage` 希望本人改密后保持当前登录态，可在 `POST /users/me/password` 之前/响应中签发新 token 或让前端静默更新 token，或仅吊销 `iat < now` 的旧 token 并返回新 token；若受冻结契约限制不改响应体，至少 `reset_user_password` 必须写入 `revoked_at`）。

### 5. [M01-P1-02] `AuditService.log` 强转 `uuid.UUID(actor_id)` 导致传入 `UUID` 对象崩溃（P1）
- **位置**：`backend/app/modules/audit/service.py:18,27`
- **原因**：`quotas/service.py:198` 与 `ai_gateway/service.py:106,146,172` 传入 `actor_id=actor.id`（`uuid.UUID`），Python 3.12 下 `uuid.UUID(actor.id)` 必抛 `AttributeError: 'UUID' object has no attribute 'replace'`。
- **修复建议**：`actor_id: uuid.UUID | str`，内部 `actor_pk = actor_id if isinstance(actor_id, uuid.UUID) else uuid.UUID(actor_id)`。

### 6. [M01-P1-03] `VITE_API_BASE_URL=/api` 双前缀隐患（P1）
- **位置**：`.env.example:43`、`docs/DEPLOYMENT.md:80`、`frontend/src/api/client.ts:51`、`frontend/src/api/sse.ts:62`
- **修复建议**：`.env.example` 与部署文档改为 `VITE_API_BASE_URL=`（留空），并在 `client.ts`/`sse.ts` 中防重处理。

### 7. [M01-P1-04] 反代后 `_client_ip` 取容器 IP 导致全校共用 10 次/分登录限流桶（P1）
- **位置**：`backend/app/modules/auth/router.py:29-30`、`backend/app/modules/users/admin_router.py:36-37`、`docker-compose.prod.yml:51`
- **修复建议**：提取公共 `get_client_ip(request)` 工具函数（在受信任代理配置下优先解析 `X-Forwarded-For` 首个客户端 IP，或为生产 `uvicorn` 配置受控 `--proxy-headers --forwarded-allow-ips`）。

### 8. [M01-P1-05] `RequireAuth` 在 `/users/me` 非 401 报错时永久白屏/骨架屏卡死（P1）
- **位置**：`frontend/src/App.tsx:35-48`
- **修复建议**：增加 `loadError` 本地状态；当 `fetchMe()` 抛出非 401 异常时展示“用户信息加载失败”卡片及“重试 / 退出重新登录”按钮。

### 9. [M01-P1-06] 依赖与环境缺口（`tzdata`、`package-lock.json`、`SITE_DOMAIN`）（P1）
- **位置**：`backend/pyproject.toml`、`frontend/`、`.env.example`
- **修复建议**：`pyproject.toml` 补 `"tzdata>=2024.1"`；生成并提交 `frontend/package-lock.json`；`.env.example` 补 `SITE_DOMAIN=localhost`。

### 10. 对 `development-summary.md` §三 五项审查重点的逐项核复（含 M01-P2-01 ~ M01-P2-04）
1. **`users/admin_router.py` 装饰器修复后权限守卫是否完整**：✅ 完整。5 个端点均挂载在 `admin_users_router` 上，均含 `Depends(get_current_user)` + `Depends(require_roles("ADMIN"))`，且目标用户均经 `_get_tenant_user_or_404` 校验租户归属。
2. **末位管理员保护并发边界（M01-P2-02）**：⚠️ 存在并发竞态。`_count_active_admins` 未加行锁，建议改为 `SELECT User.id FROM users WHERE tenant_id=... AND role='ADMIN' AND status='ACTIVE' FOR UPDATE` 统计锁定行数。
3. **登录统一文案是否仍有时间侧信道（M01-P2-01）**：⚠️ 仍存在。`user is None` 分支未执行 dummy Argon2id 校验即直接返回（~1ms vs 存在账号 ~100ms），建议初始化模块级 `_DUMMY_HASH = hash_password(...)` 并在 `user is None` 时同样执行一次校验；同时将 `hash_password`/`verify_password` 包装进 `asyncio.to_thread` 避免阻塞事件循环（**M01-P2-03**）。
4. **SSE 可选字段向后兼容（M01-P2-04）**：帧解析与可选字段本身向后兼容良好，但 `sse.ts` 在 HTTP 401 时未调用 `handleUnauthorized()` 清 token 跳登录页，建议补齐。
5. **18 表模型/迁移与 `01_数据库设计.md` §3.17/§3.18 字段比对**：18 表结构、字段类型、默认值、索引与外键级联策略 **100% 一致**；唯一阻断是 `users/models.py:33` 漏导 `text`（M01-P0-01）。
6. **其余前端契约细节（M01-P2-04）**：
   - `frontend/src/types/index.ts:64` `QuotaSummary.daily_limit` 改为 `number | null`（对齐 ADMIN 返回 `None`），`QuotaBadge.tsx:29,41` 对 `quota.daily_limit ?? 0` 做空值兜底；`IntentType` 补齐 `'ACADEMIC' | 'CAMPUS_LIFE' | 'GENERAL_CAMPUS'`；
   - `audit/router.py` 关联查询 `users.display_name` 填充 `AuditLogOut.actor_name: str | None = None`（对齐 `AdminAuditPage.tsx:22,100`）；
   - `WorkspaceLayout.tsx` 侧栏底部在 `user.role === 'ADMIN'` 时提供“管理后台（`/admin`）”快捷导航入口。

---

## 八、功能测试结果

| 测试/检查项 | 方法 | 结果 | 说明 |
|---|---|---|---|
| 后端全量语法与未定义符号检查（102 文件） | Python AST 扫描 | ❌ **失败** | 语法 0 错误，但检出 `users/models.py:33` 未定义符号 `text`（P0） |
| 18 表 ORM vs Alembic `0001`+`0002` 对账 | AST 表列提取对比 | ✅ **通过** | 18 张表表名与全部列名 100% 对齐 |
| `AuditService.log` 传入 `UUID` 行为测试 | Python 3.12 实测 | ❌ **失败** | 抛 `AttributeError: 'UUID' object has no attribute 'replace'`（P1） |
| Windows 下 `ZoneInfo("Asia/Shanghai")` 测试 | Python 3.12 实测 | ❌ **失败** | 缺 `tzdata` 抛 `ZoneInfoNotFoundError`（P1） |
| 前端 57 个 TS/TSX 依赖与未使用符号检查 | 静态扫描 | ❌ **失败** | 包依赖与路径均存在，但 `AdminLayout.tsx` / `GuidesFaqPage.tsx` 存在未使用符号必致 `tsc` 失败（P0） |
| `pytest backend/tests`（认证/权限/安全单测） | 未运行 | ⏳ **未验证** | 宿主机缺 `fastapi`/`pytest` 等依赖，且受 `M01-P0-01` 阻断 |
| 前端 `tsc --noEmit` / `vite build` / 浏览器实测 | 未运行 | ⏳ **未验证** | 缺 `frontend/node_modules`，无法启动开发服进行浏览器实测 |

---

## 九、安全审查结果

- **已落实的安全机制**：
  - 密码采用 `argon2-cffi` Argon2id（`t=3, m=64MB, p=4`）；
  - 模型密钥采用 AES-256-GCM 随机 12B nonce 加密，接口仅回传掩码；
  - `JWT_SECRET` 与 `APP_MASTER_KEY` 启动强校验，无硬编码默认弱密钥；
  - 注册接口请求体无 `role` 字段且后端强制赋值 `STUDENT`；`PATCH /users/me` 仅开放三项资料字段，杜绝自我提权；
  - 全部 SQL 查询使用 SQLAlchemy 参数化构造，未发现 SQL 注入；`SafeMarkdown` 配置 `rehype-sanitize` 拦截 `javascript:` 链接，未发现 `dangerouslySetInnerHTML`。
- **必须修复的安全/可用性缺陷**：
  - 角色变更后会话吊销机制设计缺陷导致合法重登被拒 24h，且重置密码未吊销旧 Token（`M01-P1-01`）；
  - 反代后 IP 识别错误导致限流误伤全站且审计 IP 失真（`M01-P1-04`）；
  - 不存在邮箱的登录时间侧信道（`M01-P2-01`）及末位管理员并发无锁竞态（`M01-P2-02`）。

---

## 十、尚未验证的内容（严禁视为通过）

根据手册 V1.1“不允许仅凭代码推测就标记为测试通过”的铁律，以下内容在当前环境**尚未验证**，必须在复测阶段补齐实跑证据：
1. `alembic upgrade head`（18 表建表）→ `downgrade` → `upgrade head` 真实数据库往返执行；
2. `python -m app.cli init-system` 首次执行与二次幂等执行；
3. `pytest backend/tests/test_security.py backend/tests/test_auth_and_users.py` 真实运行通过；
4. `cd frontend && npm run build`（含 `tsc`）零错误通过；
5. 前后端真实启动后的浏览器实际运行测试（注册学生账号 → 登录 → 个人资料修改 → 改密 → 退出登录黑名单生效 → 管理员登录 → 创建教师 → 角色变更后目标用户重新登录立即可用 → 禁用用户即时 401 → 重置密码强制提示 → 审计日志分页展示，检查浏览器 Console 与 Network 无异常）。

---

## 十一、是否建议进入下一开发阶段

- **结论**：**不建议进入阶段 4（校园业务模块 `CM-BIZ-001~004`）**。
- **原因**：阶段 3 作为全系统的数据库、安全鉴权与前端壳层底座，当前仍存在 3 项 P0 启动/构建/迁移阻断与 6 项 P1 核心缺陷。按手册 V1.1 补充.10 强制规则第 3、4 条，必须先由 CodeArts 完成定向修复并通过 Antigravity 独立复测后，方可推进阶段 4。

---

## 十二、复测要求

CodeArts 完成修复并提交新 Git Commit 后，需提供 `docs/quality-audit/module-01/fix-record.md`，交由 Antigravity 逐条复测：
1. 核验 `M01-P0-01` ~ `M01-P0-03` 及 `M01-P1-01` ~ `M01-P1-06` 全部修复且未引入新问题；
2. 核验 `M01-P2-01` ~ `M01-P2-04` 处理情况；
3. 在容器或本地完整依赖环境下实跑后端迁移、CLI 种子、`pytest`、前端 `npm run build` 及浏览器端到端核心用例并留存截图至 `docs/quality-audit/module-01/screenshots/`；
4. 在 `evidence/evidence-index.md` 追加登记初次审查报告与复测报告（类型 `CODEAUDIT`）。

---

### 附：面向项目负责人的四项明确回答

1. **当前模块是否可以验收？**
   **不可以验收**（审查结论：不通过）。
2. **是否必须先修复问题？**
   **是，必须先修复**全部 3 项 P0 问题与 6 项 P1 问题，并建议一并处理 4 项 P2 问题后执行复测。
3. **哪些问题最紧急？**
   - **第一梯队（P0 立修）**：① `users/models.py:33` 补导 `text`；② `AdminLayout.tsx` / `GuidesFaqPage.tsx` 清理未使用符号恢复 `tsc` 构建；③ `backend/Dockerfile` 补拷 `alembic.ini` 与 `alembic/`。
   - **第二梯队（P1 核心闭环）**：④ 将 `user_revoked:{uid}` 改为基于时间戳与 JWT `iat` 比较（解决改角色锁死 24h，并在重置密码时吊销旧会话）；⑤ `AuditService.log` 兼容 `uuid.UUID | str`；⑥ 修正 `.env.example` `VITE_API_BASE_URL` 双 `/api` 问题及补齐 `SITE_DOMAIN`、`tzdata`、`package-lock.json`；⑦ 反代真实客户端 IP 提取；⑧ `RequireAuth` 非 401 错误态兜底。
4. **是否存在可能影响整个 CampusMind 项目的架构性问题？**
   18 表数据架构、RBAC 权限模型、五类业务 Agent 注册表与模块化单体分层合理，无须推倒重来；但**会话吊销时间戳机制（`M01-P1-01`）、审计服务参数类型兼容（`M01-P1-02`）、前端 `VITE_API_BASE_URL` 拼接规则（`M01-P1-03`）及反代客户端 IP 识别（`M01-P1-04`）**属于全局公共底座缺陷，在阶段 3 一次性修妥即可保障后续阶段 4~8 平稳推进。
