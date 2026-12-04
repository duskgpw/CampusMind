# CampusMind 模块独立质量复测报告（module-01：阶段 3 用户系统与前后端基础 + 阶段 2 基线收口）

## 基本信息

- **复测模块**：`module-01`（`CM-INFRA-001` ~ `CM-INFRA-003`、`CM-CORE-001` ~ `CM-CORE-002`，含阶段 2 `CM-INIT-001` 工程基线问题合并收口）
- **复测工具与角色**：Google Antigravity（独立软件质量审查专家，只读复测模式）
- **复测时间**：2026-12-05 02:23（Asia/Shanghai）
- **Git 版本核验**：
  - 审查前版本：`b3dace9`（阶段 3 初审基准）/ `347b217`（`v0.1` 阶段 2 初审基准）
  - 修复代码版本：**`84773703e50352c5acf6e72b7d32b4e77e76bcfd`**（`8477370`，批次 A，44 文件，经 `git show --stat` 核实未混入阶段 4/5 批次 B 文件）
  - 修复文档版本：**`0650e9c92d69d9220f8b17a00a821e98e8d7cbf9`**（`0650e9c`，当前 `main` 分支 `HEAD`）
  - 工作区状态说明：当前工作区存在 5 个未提交修改文件（`guides/schemas.py`、`guides/service.py`、`knowledge/service.py`、`notices/schemas.py`、`notices/service.py`，即 `fix-record.md` 声明隔离的阶段 4/5“批次 B”）。**为确保复测客观性，本次后端迁移、种子初始化、Pytest 测试与浏览器真机联调均通过 `git archive HEAD` 导出纯净已提交版本独立执行，绝不依赖未提交工作区代码。**
- **对照依据**：
  - 初次审查报告：`docs/quality-audit/module-01/initial-audit-report.md`、`docs/quality-audit/stage-02/initial-audit-report.md`
  - 修复记录：`docs/quality-audit/module-01/fix-record.md`
  - 手册规范：《CampusMind 全流程开发操作手册 v1.1》第十章补充.4 第六步 & 补充.7

---

## 一、原始问题修复情况（逐条复测）

| 原始编号 | 原等级 | 问题描述 | 复测核验方式与证据 | 复测标记 |
|---|---|---|---|---|
| **M01-P0-01** *(S2-P0-01)* | **P0** | `users/models.py` 漏导 `sqlalchemy.text`，导入模型即抛 `NameError` | 核查 `backend/app/modules/users/models.py:6` 已补入 `text`；全量 AST 未定义符号扫描 `backend/app/` 为 0；容器内真实运行 `alembic`、`cli`、`uvicorn`、`pytest` 均正常导入 | **已修复** |
| **M01-P0-02** *(S2-P0-03)* | **P0** | 前端 `AdminLayout.tsx` / `GuidesFaqPage.tsx` 未使用导入与形参致 `tsc` 构建失败 | 核查 `AdminLayout.tsx`、`GuidesFaqPage.tsx`、`sheet.tsx`、`AdminKnowledgePage.tsx`、`ChatPage.tsx` 已清理；独立实跑 `npx --no-install tsc --noEmit`（`TSC_EXIT=0`）与 `vite build`（`VITE_BUILD_EXIT=0`，2018 模块打包成功） | **已修复** |
| **M01-P0-03** *(S2-P0-02)* | **P0** | `backend/Dockerfile` 未打包 `alembic.ini` 与 `alembic/` | 核查 `backend/Dockerfile:19-20` 已补 `COPY`；对**不挂卷**的 `campusmind-api:latest` 镜像实跑 `ls /app/alembic/versions/` 确认 `0001`/`0002` 存在，并在独立库实跑 `upgrade head -> downgrade base -> upgrade head` 全部成功 | **已修复** |
| **M01-P1-01** | **P1** | 改角色后 `user_revoked` 锁死用户 24h；改密/重置密码未吊销旧令牌 | 核查 `core/security.py` 新增单调纳秒 `iat_ns`、`users/service.py` 改存纳秒时间戳并支持 `exempt_jti`（本人改密保活当前会话并吊销旧会话）、`deps.py` 精确比对 `iat_ns <= revoked_ns`；`pytest` 用例 `test_role_change_and_reset_allow_relogin_while_revoking_old_token` 与真实浏览器 Step 2/4/6 实测通过 | **已修复** |
| **M01-P1-02** *(S2-P1-03)* | **P1** | `AuditService.log` 强转 `uuid.UUID(actor_id)` 致配额/模型管理接口 500 | 核查 `audit/service.py:18,27` 已兼容 `uuid.UUID \| str`；纯净 `HEAD` 实跑 `test_ai_gateway_and_quotas.py` 全绿 | **已修复** |
| **M01-P1-03** *(S2-P1-01)* | **P1** | `.env.example` `VITE_API_BASE_URL=/api` 导致 `/api/api/v1/...` 双前缀 404 | `.env.example:44` 与 `docs/DEPLOYMENT.md` 已改为空串；`frontend/src/api/client.ts:51-58` `buildUrl` 增加 `/api` 前缀去重保护，`sse.ts:62` 统一调用 `buildUrl` | **已修复** |
| **M01-P1-04** | **P1** | 反代后 `_client_ip` 取容器 IP 致全校共用 10 次/分限流桶且审计 IP 失真 | `common/deps.py:28-38` 新增 `get_client_ip()` 读取 `X-Forwarded-For` 首跳与 `X-Real-IP`，在默认生产拓扑（Caddy 默认剥离外部伪造头 + `api` 仅绑定 `127.0.0.1:8000`）下已解决共用限流桶与审计失真问题；**但未做 `TRUSTED_PROXY_IPS` 来源校验**，直连 `:8000` 或采用 `nginx.conf.example`（`$proxy_add_x_forwarded_for`）时客户端可伪造请求头绕过限流（降级为 P2 残余风险，见第四节） | **部分修复** |
| **M01-P1-05** | **P1** | `RequireAuth` 在 `/users/me` 发生 5xx/断网时永久卡死骨架屏 | 核查 `frontend/src/App.tsx:42-88` 已实现 `loadError` 错误卡片及“重试 / 退出重新登录”恢复操作 | **已修复** |
| **M01-P1-06** *(S2-P1-02)* | **P1** | 缺 `tzdata`、`frontend/package-lock.json`、`.env.example` 缺 `SITE_DOMAIN` | `backend/pyproject.toml:29,37` 已补 `tzdata>=2024.1` 与 dev 依赖 `anyio>=4.4`；`frontend/package-lock.json` 已入库；`.env.example:45` 已补 `SITE_DOMAIN=localhost` | **已修复** |
| **M01-P2-01** | **P2** | 不存在邮箱登录跳过 Argon2id 存在时间侧信道 | `auth/service.py:31,87-89` 新增 `_DUMMY_PASSWORD_HASH`，`user is None` 时同样经线程池执行 Argon2id 校验 | **已修复** |
| **M01-P2-02** | **P2** | 末位管理员保护 `_count_active_admins` 无行级锁竞态 | 核查 `users/service.py:261-274` 已改为 `select(User.id).where(...).with_for_update()` 加行锁统计 | **已修复** |
| **M01-P2-03** | **P2** | 同步 Argon2id 直接在 `async def` 中调用阻塞事件循环 | `auth/service.py:67,88,91` 与 `users/service.py:59,62,153,244` 已全部改为 `await asyncio.to_thread(...)` | **已修复** |
| **M01-P2-04** *(S2-P2-02)* | **P2** | 前端契约细节（`sse.ts` 401、`QuotaSummary.daily_limit` 可空、`IntentType`、`actor_name`、侧栏后台入口） | 5 项子问题逐一核实源码并通过浏览器实测确认：`/admin/audit` 操作人列已显示 `admin`；`WorkspaceLayout` 侧栏管理员可见并可点击进入 `管理后台` | **已修复** |
| **M01-P3-01** *(S2-P3-01)* | **P3** | `alembic/env.py` 注释、`build.sh` 编译范围、`main.py` 探针连接池 | 非阻塞优化项，已由开发团队排入后续阶段收尾清单 | **未修复** *(P3 延期，不阻塞)* |

> 另注：阶段 2 报告中的 `S2-P2-01`（管理端模型 `base_url` SSRF 校验）属阶段 5 `ai_gateway` 域，开发团队已列入阶段 4/5 安全加固计划跟踪，不阻塞 `module-01` 验收。

---

## 二、新发现的问题（本次真实浏览器复测检出）

### 1. [NEW-P2-01] 全局 `Toaster` 原地修改同一 `memoryState` 引用，导致全站 `toast()` 提示框不渲染（P2）
- **文件及位置**：`frontend/src/components/ui/toast.tsx` 第 115–121 行、第 166–176 行
- **发现过程**：该文件为 `v0.1` 历史基线代码（非 `8477370` 新引入，此前因缺 `node_modules` 未能运行浏览器测试而潜伏）。本次真实浏览器端到端复测第 2 步点击“保存资料”与“确认修改密码”时，虽后端返回 HTTP 200 且状态更新成功，但浏览器 `[role="region"] Notifications (F8)` 始终为空，未弹出成功 Toast。
- **代码根因**：
  ```ts
  const memoryState: ToastState = { toasts: [] };
  function dispatch(action: Action) {
    memoryState.toasts = reducer(memoryState, action).toasts;
    listeners.forEach((listener) => listener(memoryState));
  }
  ```
  `dispatch` 原地修改了同一个 `memoryState` 对象的 `.toasts` 属性，再将**同一对象引用**传给 `React.useState` 的 `setState`。React 18 通过 `Object.is(prevState, nextState)` 判定引用未变，直接跳过重渲染，导致全站所有成功/失败 `toast(...)`（包括登录输错密码时的报错提示、后台越权/末位管理员拦截报错提示）均无法显示在界面上。
- **影响**：不影响数据正确性与权限安全（属于 P2 用户体验问题），但会导致接口报错时用户看不到错误原因提示。
- **修复建议（2 行修复，建议在阶段 4 首批前端提交中带入）**：
  1. 将第 115 行改为 `let memoryState: ToastState = { toasts: [] };`，第 119 行改为 `memoryState = reducer(memoryState, action);`（确保每次返回新对象引用）；
  2. 将第 176 行 `useEffect` 依赖数组由 `[state]` 改为 `[]`，避免每次状态变化重复解绑/注册监听器。

### 2. [NEW-OBS-01] `fix-record.md` §六“pytest 全量 55 passed”测试环境口径纠偏（证据规范观察项）
- **核查事实**：`fix-record.md` 第 63 行记录 `pytest 全量 55 passed`。经 Antigravity 提取**纯净已提交 `HEAD`（`0650e9c`/`8477370`，不含工作区未提交的 5 个批次 B 文件）**独立运行全量 `pytest tests/`，真实结果为 **`49 passed, 6 failed`**——其中：
  - **`module-01` 范围（`test_security.py` + `test_auth_and_users.py` 共 23 项）**：**23 passed, 0 failed（100% 通过）**；
  - 其余已通过模块（`test_ai_gateway_and_quotas.py`、`test_chat_and_rag.py`、`test_service_requests.py` 共 26 项）：**26 passed, 0 failed**；
  - 失败的 6 项全部位于**阶段 4（`test_notices_and_guides.py` 5 项）**与**阶段 5（`test_knowledge_pipeline.py` 1 项）**，原因正是 `05_阶段4开发计划_DiffFirst.md` 中待审批的 RFC-001/RFC-002（预研基线 `notices`/`guides` 未在 service 内 `commit` 且必填 `category` 未设默认值）。
- **结论**：这反向证明了 Commit `8477370` 确实严格遵守了批次边界、未偷塞阶段 4/5 未审代码，且 `module-01` 本身 100% 通过测试；但后续撰写 `fix-record.md` 时须区分“纯净 Commit 实测结果”与“含工作区未提交修改的实测结果”，确保证据链严谨。

---

## 三、回归测试结果（Antigravity 独立实跑记录）

所有初审报告第十节列出的“尚未验证项”已在本次复测中全部完成独立真机验证（测试后已清理临时容器与临时测试库，未污染开发环境）：

| 序号 | 验证项目 | 执行方式（基于纯净 `HEAD 0650e9c`） | 实际结果 |
|---|---|---|---|
| 1 | 镜像内 Alembic 打包与 18 表迁移升降级往返 | 独立库 `campusmind_retest` 实跑 `alembic upgrade head -> downgrade base -> upgrade head` | ✅ **通过**（`pg_tables` 实测 19 张表 = 18 业务表 + `alembic_version`） |
| 2 | `python -m app.cli init-system` 种子与幂等性 | 连续执行 2 次 `init-system`（配置 `INITIAL_ADMIN_EMAIL`） | ✅ **通过**（首次创建 `ynufe` 租户、2 条配额、4 个知识分类、5 类业务 Agent、初始管理员；二次全部幂等跳过，退出码 0） |
| 3 | `module-01` 安全与认证用户自动化测试 | 容器挂载纯净 `HEAD` 执行 `pytest tests/test_security.py tests/test_auth_and_users.py -v` | ✅ **通过（`23 passed in 12.84s`）** |
| 4 | 前端 TypeScript 严格类型检查与生产打包 | 实跑 `npx --no-install tsc --noEmit` 与 `vite build` | ✅ **通过**（`TSC_EXIT=0`，`VITE_BUILD_EXIT=0`，2018 模块构建耗时 5.62s） |
| 5 | 浏览器端到端全链路实测（6 步） | 启动纯净 `HEAD` API（`:8000`）+ Vite（`:5173`），浏览器实测：学生注册（渲染“云南财经大学”、角色强制学生、无后台入口）→ 个人中心（30 次额度展示、改名即时同步侧栏、改密保活当前会话、登出）→ 管理员登录（侧栏出现“管理后台”入口并跳转 `/admin/users`）→ 变更学生为教师 + 重置密码生成临时密码（出现“待改密”徽标）→ 审计日志（`USER_ROLE_CHANGE` / `USER_PASSWORD_RESET`，操作人显示 `admin` 而非 UUID）→ 被改角色/重置密码的教师用临时密码重登（无 401 死循环、个人中心显示“教师”与 100 次额度、顶部弹出红色临时密码改密警告横幅） | ✅ **核心业务全通过**（Console 错误 **0**，HTTP ≥400 失败请求 **0**；唯一 UI 瑕疵为 `NEW-P2-01` Toast 不弹出；截图已归档至 `docs/quality-audit/module-01/screenshots/retest_step6_teacher_profile_and_temp_pw_banner.png`） |

---

## 四、仍然存在的风险（P2/P3 跟踪清单，不阻塞当前验收）

1. **`[NEW-P2-01]` 全局 `toast.tsx` 状态引用未更新导致 Toast 提示不显示**：建议在阶段 4 前端任务（`CM-BIZ-003`/`004`）启动时优先用 2 行补丁修复，并在阶段 4 复测中验证错误/成功 Toast 正常弹出。
2. **`[M01-P1-04 残余 P2]` `get_client_ip` 代理信任边界**：默认生产方案（Caddy + `api` 绑定 `127.0.0.1`）安全；但若直连 `:8000` 或使用 `deploy/nginx.conf.example`（`$proxy_add_x_forwarded_for`），客户端可伪造 `X-Forwarded-For` 首跳绕过登录限流。建议在阶段 4 或阶段 7 安全加固中增加 `TRUSTED_PROXY_IPS` 配置校验，并将 `nginx.conf.example` 改为受控透传。
3. **`[S2-P2-01]` 管理端 AI 模型 `base_url` SSRF 校验**：须在阶段 5（`CM-AI-001`）提交审查前完成协议与内网/元数据地址拦截。
4. **工作区未提交“批次 B”文件管理**：当前工作区保留的 5 个 `notices`/`guides`/`knowledge` 修改须待阶段 4 RFC-001/RFC-002 获批后再纳入阶段 4/5 对应模块提交，切勿在未审状态下混入其他分支。

---

## 五、最终复测结论

- **最终复测结论**：**通过**（初审全部 **3 项 P0** 与 **6 项 P1 阻断问题**均已消除并经独立真机实跑验证，未发现阻碍 `module-01` 及阶段 2 初始化基线验收的 P0/P1 问题；剩余及新发现问题均为 P2/P3 级且已完整建档跟踪）。

---

## 六、是否建议项目负责人验收

- **建议**：**建议项目负责人正式准予阶段 2（架构冻结与初始化基线）与阶段 3（`module-01` 用户系统与前后端基础，Commit `8477370` / `0650e9c`）通过验收，并批准进入阶段 4（校园业务模块）开发。**
- **附带执行条件（交由主控 Agent 在阶段 4 落实）**：
  1. 在阶段 4 前端开发（4-C）中顺带修复 `frontend/src/components/ui/toast.tsx` 的 `memoryState` 引用更新问题（`NEW-P2-01`）；
  2. 在 `evidence/evidence-index.md` 追加登记本复测报告 `docs/quality-audit/module-01/retest-report.md`（类型 `CODEAUDIT`）及截图证据。
