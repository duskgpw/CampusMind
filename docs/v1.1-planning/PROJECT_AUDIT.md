# CampusMind V1.1 现有项目整体与功能审计报告 (`PROJECT_AUDIT.md`)

- **审计角色**：首席软件架构师
- **审计基准时间**：2026-12-10
- **审计基线代码**：Git HEAD `a0bed5e`（工作区干净；核心业务代码冻结于 `4dab9b5`）
- **审计约束**：只读代码/配置/证据核查，未修改任何源码、数据库或配置；无法在当前会话直接实跑验证的外部条件已明确标注「待验证」。
- **修订记录（2026-12-11，R2 整改）**：依据独立复核 `review/V1.1_INDEPENDENT_REVIEW_DIFF.md` §2.2/§2.3（D-01~D-07、L-01~L-06）与 `V1.1_BLOCKER_RESOLUTION_MATRIX.md` G-20 表述纪律修订本文件：修正 7 处绝对化/超证据表述，补齐 6 处漏报，`tenant_id` 覆盖口径统一为 16/18。**总体结论方向不变**；未实跑项一律标注「未验证/待验证」。

---

## 第一部分：项目整体技术栈与工程基线审计

### 1. 当前项目目录结构

```text
CampusMind/
├── 01 项目需求与PRD/                 # V1.0 阶段性 PRD、任务清单、阶段 4~7 开发计划
├── backend/                          # FastAPI + SQLAlchemy 异步后端与 ARQ Worker
│   ├── alembic/versions/             # 0001_initial_schema.py (16表), 0002_agent_registry_and_run_logs.py (2表)
│   ├── app/
│   │   ├── common/                   # deps.py (鉴权/RBAC/IP), exceptions.py, rate_limit.py, schemas.py (Envelope/PageData)
│   │   ├── core/                     # config.py, database.py, logging.py, net_guard.py (SSRF), redis.py, security.py
│   │   ├── models/                   # __init__.py 统一导出 18 个 ORM 模型
│   │   ├── modules/                  # 10 个业务域模块：ai_gateway, audit, auth, chat, guides, knowledge, notices, quotas, tenants, tickets, users (共11目录)
│   │   ├── cli.py                    # 受控运维 CLI (init-system / create-admin)
│   │   ├── main.py                   # FastAPI 装配入口 (中间件/异常处理/健康探针/18个Router装配)
│   │   └── worker.py                 # ARQ 异步 Worker 入口 (process_document)
│   ├── tests/                        # 11 个测试文件 + conftest.py
│   ├── Dockerfile                    # Python 3.12-slim 镜像
│   └── pyproject.toml                # 依赖与 ruff/pytest 配置
├── frontend/                         # React + TypeScript + Vite 前端 SPA
│   ├── src/
│   │   ├── api/                      # fetch 统一封装 (client.ts / sse.ts) 与 12 个业务 API 模块
│   │   ├── components/               # layout (WorkspaceLayout/AdminLayout), shared, ui (Radix)
│   │   ├── hooks/                    # useSSEChat.ts, useTenantConfig.ts, useTheme.ts
│   │   ├── pages/                    # auth (2页), workspace (6页), admin (8页)
│   │   ├── stores/                   # authStore.ts (Zustand)
│   │   └── types/index.ts            # 全局类型定义
│   ├── package.json
│   └── vite.config.ts
├── campus-data/                      # 云南财经大学公开知识库语料（36 份台账文件）与 README.md
├── deploy/                           # Caddyfile, nginx.conf.example, scripts/backup.sh, restore.sh
├── docs/                             # S2 冻结文档 (API/architecture/database/DEPLOYMENT) 与 quality-audit 报告
├── documentation/                    # V1.0 原始基线设计文档与操作手册
├── evidence/                         # 全流程开发证据、阶段 7 评测报告与截图
├── scripts/                          # 运维/入库/评测/联调脚本 (eval_32_questions.py, tls_bridge.py 等)
├── docker-compose.yml                # 开发环境编排 (postgres, redis, api, worker)
├── docker-compose.prod.yml           # 生产环境编排 (含 Caddy HTTPS + internal 网络隔离)
├── .env.example                      # 环境变量模板
└── build.sh                          # Phase E 轻量编译检查脚本
```

### 2. 技术栈与基础设施证据清单

| 审计项 | 实际情况 | 证据文件 / 配置路径 |
|---|---|---|
| **前端技术栈** | React 18.3.1 + TypeScript 5.6.3 + Vite 5.4.11 + Tailwind CSS 3.4.15 + Radix UI 组件集 + TanStack React Query 5.62.0 + Zustand 5.0.1 + React Router DOM 6.28.0 + `react-markdown`/`remark-gfm`/`rehype-sanitize` + `lucide-react` | `frontend/package.json`、`frontend/vite.config.ts`、`frontend/tailwind.config.ts`、`frontend/src/App.tsx` |
| **后端技术栈** | Python >=3.12 + FastAPI >=0.115 + Uvicorn >=0.30 + Pydantic v2 >=2.8 / pydantic-settings + Redis >=5.0 + ARQ >=0.26 + httpx >=0.27 + tiktoken >=0.7 + PyMuPDF (`pymupdf>=1.24`) + `python-docx>=1.1` + `argon2-cffi` + `pyjwt` + `cryptography` | `backend/pyproject.toml`、`backend/app/main.py`、`backend/app/worker.py` |
| **数据库类型** | PostgreSQL 16（镜像 `pgvector/pgvector:pg16`），开启 `pgcrypto` 与 `vector`（pgvector）扩展。**多租户字段覆盖（D-06 口径）**：18 张表中 16 张含 `tenant_id` 外键；`tenants` 为租户根表、`messages` 无 `tenant_id`（仅经 `conversation_id` 间接归属，属真实隔离弱点） | `docker-compose.yml`、`docker-compose.prod.yml`、`backend/alembic/versions/0001_initial_schema.py`、`backend/app/modules/chat/models.py#L40-L60` |
| **ORM / 数据访问方式** | SQLAlchemy 2.0 异步 ORM（`sqlalchemy[asyncio]>=2.0.30` + `asyncpg>=0.29`），`AsyncEngine`（`pool_size=20, max_overflow=20`）+ `async_sessionmaker(expire_on_commit=False)`；Alembic 异步迁移 | `backend/app/core/database.py`、`backend/app/models/__init__.py`、`backend/alembic/env.py` |
| **向量数据库** | PostgreSQL 内置 `pgvector` 扩展（`pgvector>=0.3`），向量列 `knowledge_chunks.embedding` 为 `Vector(1024)`，建有 HNSW 余弦距离索引 `idx_kb_chunks_embedding_hnsw`（`vector_cosine_ops`, `m=16, ef_construction=64`） | `backend/app/modules/knowledge/models.py`、`backend/alembic/versions/0001_initial_schema.py#L413-L416` |
| **Embedding 模型及接口** | 经 `LLMGateway.create_embeddings` 调用 OpenAI 兼容 `/embeddings` POST 接口，按 `EMBEDDING_BATCH_SIZE=10` 分批，显式携带 `dimensions=1024`、`encoding_format="float"`；模型配置存于 `ai_model_configs`（`model_type='EMBEDDING'`）。联调已验证阿里云百炼 `text-embedding-v3`。**注意**：Embedding 不做主备切换，依赖 ARQ 重试 | `backend/app/modules/ai_gateway/gateway.py#L176-L215,#L436-L471`、`backend/app/core/config.py#L33-L34`、`evidence/08-testing-reports/阶段7_全链路测试报告.md` |
| **大模型调用方式** | 自研 `LLMGateway` 通过 `httpx.AsyncClient` + `net_guard.prepare_safe_request`（防 SSRF：DNS 解析校验 + 连接绑定 IP + Host/SNI 透传 + `trust_env=False` + `follow_redirects=False`）调用 OpenAI 兼容 `/chat/completions`（流式 SSE 与非流式）。支持 `PRIMARY`/`BACKUP` 故障切换（首包 8s 超时/429/5xx 且未吐出正文 delta 时切换，共享总预算 30s）。API Key 采用 AES-256-GCM 加密存储 | `backend/app/modules/ai_gateway/gateway.py`、`backend/app/core/net_guard.py`、`backend/app/core/security.py#L85-L108` |
| **RAG 实现方式** | **入库**：上传→写盘 `UPLOAD_DIR`→ARQ `process_document`→`extract_pages`（PDF/DOCX/TXT/MD + 平均每页有效字 <20 扫描件拦截）→`chunk_document`（600 字切片/100 字重叠 + 上下文前缀）→`create_embeddings`→单事务删旧插新。<br>**检索**：`KnowledgeRetriever.search` + `AgentOrchestrator._retrieve`（Skill 分类优先 + `RETRIEVAL_STRONG_SCORE=0.58` 质量门 + 全库归并 + `ServiceGuide` 关键词回退），强过滤 `tenant_id + READY + ACTIVE + 未过期` 及 `RETRIEVAL_MIN_SCORE=0.45`，按 `document_id` 聚合包入 `<untrusted_campus_docs>` XML 沙箱并生成 `【资料N】` 引用卡片 | `backend/app/modules/knowledge/parsers.py`、`chunker.py`、`retriever.py`、`tasks.py`、`backend/app/modules/chat/agents/orchestrator.py#L562-L704`、`backend/app/modules/chat/prompts.py` |
| **Agent 实现方式** | Hybrid 意图路由（规则关键词/正则快速通道 + 轻量 LLM 7 分类 JSON 输出）→ `AgentRegistryService` 加载 DB 启用列表 → `AgentOrchestrator` 按 `SINGLE`/`SEQUENTIAL`/`PARALLEL`（上限 2）调度内置 7 个无状态 `BaseAgentSkill` 子类，多分支经 `_master_merge` 汇总，写入 `agent_run_logs` | `backend/app/modules/chat/intent_router.py`、`backend/app/modules/chat/agents/orchestrator.py`、`registry.py`、`backend/app/modules/chat/skills/*.py` |
| **用户认证方式** | Argon2id（`argon2.PasswordHasher()`，线程池异步校验 + 假哈希防枚举侧信道）+ HS256 JWT（含 `sub`/`role`/`tid`/`jti`/`iat`/`iat_ns`/`exp`，默认 24h）+ Redis 双重吊销（`token_blacklist:{jti}` 与纳秒级 `user_revoked:{user_id}`）+ DB 实时校验 `ACTIVE` 与 `tenant_id` | `backend/app/core/security.py`、`backend/app/common/deps.py#L73-L108`、`backend/app/modules/auth/service.py` |
| **权限管理方式** | 基于角色的访问控制（RBAC）：`require_roles(*roles)` 依赖守卫支持 `STUDENT`/`TEACHER`/`ADMIN`；结合资源归属校验（`Ownership`，如会话 `user_id` 校验、工单提交人/被指派人/ADMIN 三重校验、教师仅可改删本人未置顶通知）；管理员隐私硬隔离（无接口查看他人对话正文） | `backend/app/common/deps.py#L111-L119`、`backend/app/modules/chat/service.py#L97-L104`、`backend/app/modules/tickets/service.py#L83-L93`、`backend/app/modules/notices/service.py` |
| **部署方式** | Docker Compose 容器编排：`docker-compose.yml`（开发：PG/Redis/api/worker + 本地 Vite `:5173`）；`docker-compose.prod.yml`（生产：PG/Redis 仅挂 `internal: true` 隔离网络，Redis 开 AOF，Caddy 2 终结 HTTPS、反代 `/api/*` 并对 SSE 端点设 `flush_interval -1`、托管 `frontend/dist`）；备选 `deploy/nginx.conf.example` 与备份/恢复脚本。**本地网络特殊依赖**：开发容器出站 TLS 经宿主机 `scripts/tls_bridge.py` 透传 | `docker-compose.yml`、`docker-compose.prod.yml`、`deploy/Caddyfile`、`deploy/nginx.conf.example`、`deploy/scripts/backup.sh`、`backend/Dockerfile` |
| **测试体系** | **后端单测/集成**：`pytest` + `anyio`，连接独立库 `campusmind_test` 与 Redis db15，共 11 个测试文件（128 个 `def test_*`，含参数化共 137 个用例），提供 `mock_llm` 与真实 uvicorn `llm_http_mock`。<br>**全栈/E2E**：`scripts/eval_32_questions.py`（32 题评测）、`scripts/e2e_three_states_playwright.py`（浏览器三态 E2E）、`h06_expired_check.py`、`dynamic_control_check.py`。<br>**前端**：`tsc --noEmit` + `vite build`（暂无 Vitest/Jest 单元测试组件库） | `backend/tests/conftest.py`、`backend/tests/test_*.py`、`scripts/*.py`、`evidence/08-testing-reports/阶段7_全链路测试报告.md` |

---

## 第二部分：现有功能完整性与调用链审计

> 审计原则：不仅检查路由或前端页面是否存在，而是逐一穿透 `Frontend API/Page -> FastAPI Router -> Service/Orchestrator -> ORM/DB/Redis/Worker` 完整调用链。

| # | 功能项 | 当前状态 | 完整调用链与证据核查 | 存在的缺口 / 问题 |
|---|---|---|---|---|
| 1 | **注册和登录** | **已完成且通过测试** | `LoginPage.tsx`/`RegisterPage.tsx` → `auth.ts` → `auth/router.py`（`/register`、`/login` 按 IP 10次/分滑窗限流；`/logout` 写黑名单）→ `auth/service.py`（强制注册为 `STUDENT`、防重唯一索引、Argon2id 线程池+假哈希防枚举）→ `test_auth_and_users.py`、`test_security.py` + 浏览器实测通过 | 暂无个人业务档案初始化创建；`role_applications` 教师身份申请入口未开放（表已建未用） |
| 2 | **用户管理** | **已完成且通过测试** | `ProfilePage.tsx`/`AdminUsersPage.tsx` → `users/router.py`（`/users/me` 查改资料、改密保活当前会话）与 `users/admin_router.py`（分页/筛选/新建师生/启停/改角色/重置临时密码+末位管理员行锁+审计）→ `users/service.py` | `users` 表仅含基础字段（`display_name`/`campus_id_no`/`department`），缺少 V1.1 所需的学生（学院/专业/年级/班级/宿舍）及教师（职称/授课课程）结构化档案 |
| 3 | **角色权限** | **部分实现** | RBAC `require_roles` 覆盖所有管理端点及教师通知/工单；资源归属校验覆盖会话、工单；`role_change` 后吊销旧 JWT 立即生效 | 1) `role_applications`（学生申请教师角色）ORM 已建但**无任何路由/服务/UI**，表字段含 `applicant_id`/`status`/`reviewer_id` 及 **`review_comment`/`reviewed_at`**（`users/models.py:44-70`，迁移 `0001:68-86`；L-05 补列原文档漏记的两个字段）；<br>2) 缺乏 **Tool Calling 工具级权限控制** 与 **个人私有数据（知识/记忆/任务/日程）权限模型**；<br>3) `Admin` 默认行为未限制“不可跨权读取个人私有知识库”（因个人知识库尚未建立） |
| 4 | **校园知识库** | **已完成且通过测试** | `AdminKnowledgePage.tsx` → `knowledge/admin_router.py` → `knowledge/service.py`（分类 CRUD、文档列表/详情切片预览、双状态 `processing_status` + `effective_status`、过期时间控制、重索引/全量重索引、删除级联清理磁盘文件） | 1) 仅支持**租户级公共知识库**，完全没有 `owner_id` / `knowledge_scope` 个人私有空间；<br>2) 上传/管理锁定 `ADMIN`；<br>3) IP 采集口径（L-06 限定）：`knowledge/admin_router.py:43-44` 自定义 `_client_ip` 直接取 `request.client.host`，**仅此一处与 `ai_gateway` 一处未复用** `common/deps.py:28-38` 的共享 `get_client_ip`；`auth`/`users`/`notices`/`guides`/`tickets` 其余 5 个模块已复用，不构成全仓 IP 采集失效 |
| 5 | **文档上传与解析** | **已完成且通过测试** | `upload_document` 校验扩展名（`pdf/docx/txt/md`）与 `MAX_UPLOAD_MB=20`、SHA-256 摘要、写入磁盘 → `enqueue_process_document` 投递 ARQ → `worker.py` (`process_document`) → `parsers.py`（PyMuPDF/python-docx/UTF-8+GB18030 + 扫描件 <20 字/页拦截至 `FAILED`）→ `chunker.py`（600/100 切片）→ `LLMGateway.create_embeddings` → 单事务落库 `knowledge_chunks` | 1) 目前仅服务于公共知识库；<br>2) 官网部分扫描版 PDF 缺 OCR 能力（仅拦截报错）；<br>3) 本地文件存储于容器卷 `UPLOAD_DIR`，暂无用户级配额与目录隔离 |
| 6 | **RAG 检索** | **已完成且通过测试** | `orchestrator.py:_retrieve` → 分类编码白名单向量检索 `_search_categories`（`pgvector` 余弦）→ `RETRIEVAL_STRONG_SCORE=0.58` 质量门 → 不足时合并 `KnowledgeRetriever.search` 全库检索 → 无命中且为 `service` 时回退 `GuideService.list_for_ai` → `wrap_untrusted_docs` XML 沙箱 + `build_citations` 按文档聚合编号；0 命中强制注入 `NO_EVIDENCE_INSTRUCTION` | 1) 仅检索公共知识库，**不支持个人私有知识检索与公共+个人联合检索**；<br>2) 暂无 BM25/关键词混合检索与 Rerank 重排序（依赖纯向量 + `ServiceGuide` 字符重叠兜底）；<br>3) `NoticeService.list_published_for_ai` 与 `FaqService.list_for_ai` 已在 Service 层实现但**未被检索链调用** |
| 7 | **AI 对话** | **已完成且通过测试** | `ChatPage.tsx` (`useSSEChat.ts` / `sse.ts`) → `chat/router.py`（`precheck_message` 限流+日配额）→ `chat/service.py:_run_chat_pipeline`（加载最近 4 轮历史 → `route_intent` → 用户消息落库 → `AgentOrchestrator` → 5 帧 SSE `meta/citations/delta/done/error` → 助手消息落库 + 首轮标题生成 + 断开部分持久化） | 1) `QuotaPolicy.max_input_chars` 在 DB 和 Schema 中定义，但 `chat/schemas.py:59` 硬编码 `max_length=2000`，未调用 `QuotaService.get_role_policy()` 动态校验（该服务方法已实现但全仓零调用）；<br>2) **个人查询拦截（D-02 修正表述）**：`intent_router.py:115-116` 命中 `PRIVATE_HINTS`/`_PRIVATE_PATTERNS` 时确定性拒答且不调 LLM，但「我的考试安排」等表述不在词典内会落入 `ACADEMIC` 路由；`_should_bypass_quick_route`（`:102-109,157`）在历史非空且短问句含指代词时绕过快速通道、改由 LLM 分类（`:174-189`），**无二次隐私兜底**——属真实安全缺口，非「一刀切拦截」；<br>3) **备用模型（D-07 改为待验证）**：仓库配置层（`core/config.py`）无任何模型端点定义，端点由管理端 DB `ai_model_configs` 录入，`cli.py init-system` 不种子模型配置；现有证据仅支撑「备用 qwen-plus 遇 403/429」，「同源 DeepSeek 模拟端点」**超出可追溯证据、判为待验证**，需以运行时 DB/环境取证确认；异构容灾（真实非同源 Backup Key）**待验证** |
| 8 | **Agent 调度** | **部分实现** | `AdminAgentsPage.tsx` / `admin_agents_router.py` 管理 `agent_registry`；运行时 `AgentOrchestrator` 加载启用列表并按意图或路由计划执行 `SINGLE`/`SEQUENTIAL`/`PARALLEL` + `_master_merge` + `agent_run_logs` | 1) **`SEQUENTIAL` 模式未传递前序 Agent 输出**，串行执行但输入完全相同（`orchestrator.py:283-295,376-381,448-453` 复用同一 `base_ctx`）；<br>2) **管理端配置生效范围（D-01 修正表述）**：仅 `duty_prompt`/`tool_whitelist`/`model_type` **三项**对运行期零影响（`registry.py:20-28` DTO 仅 5 字段、运行期检索两项零命中）；`enabled`/`sort_order`/`supported_intents`/`display_name` **真实生效**（`orchestrator.py:177-178,192-193,719-720`、`registry.py:52,72-80`），写后 `invalidate_cache`；<br>3) **自定义新增 Agent 无法执行**（`_SKILL_BY_AGENT_KEY` 硬编码 4 个键）；<br>4) **`POST /admin/agents/{id}/test` 为空探测**，仅判断 `agent.enabled`（`latency_ms` 为本地 `perf_counter` 差值，非真实连通延迟）；<br>5) 无基于角色（学生/教师）的个人助手路由（D-05：角色未参与调度与工具鉴权，仅在 `SkillContext.user` 中透传）；<br>6) **L-03 漏报补充**：启用列表非空但候选全被禁用时存在强制降级 `general` 分支（`orchestrator.py:198-206`），这是 DB 启停真实生效的证据；<br>7) **L-04 漏报补充**：`MAX_AGENT_ROUNDS=3` 仅作 `items[:3]` 候选列表截断（`orchestrator.py:48,217`），不构成 ReAct 轮次循环 |
| 9 | **Tool Calling** | **部分实现（存在本质缺口）** | `chat/service.py:run_builtin_tools` 在调 LLM 前用关键词/正则匹配用户输入，支持 `get_current_datetime()` 与受限算术表达式 `safe_calculate()`。**能力口径（D-04 修正）**：AST 白名单（`service.py:142-155`）除四则外还含 `%`/`//`/`**` 与一元正负，结果上限 `1e15`、幂指数上限 100（`184-190`），并做 `×÷^（）` 等符号归一化（`193-210`），故为「日期时间 + 受限算术表达式」而非「仅四则运算」。**注入链路（L-01 补漏）**：`service.py:380` → `orchestrator.py:235,293` → `skills/base.py:31` → 5 个 Skill 的 system prompt（`academic.py:38-39`、`service.py:47-48`、`campus_rag.py:46-47`、`hybrid.py:32-33`、`general.py:24-26`），即工具结果以 `<tool_results>` **文本**注入，由模型「自觉」采用 | 1) **无 LLM 自主 Function Calling / `tools` 协议**（`LLMGateway._chat_payload` 不传 `tools`）；<br>2) `run_builtin_tools` 命中首个即 `return`，未支持多工具连续调用（`tool_calls` 变量全程不自增，无 ReAct 语义）；<br>3) `cli.py` 种子的 `tool_whitelist`（`kb_search`/`doc_search`/`info_digest`）**无对应工具实现和运行时白名单鉴权**；但需区分（L-02 补漏）：同一白名单中的 `datetime`/`calculate` **已被上述前置规则部分实现**，不应解读为「白名单全部空转」；<br>4) 没有任何可读写校园业务数据库的业务工具 |
| 10 | **会话记忆** | **部分实现** | `chat/service.py:load_recent_messages` 仅加载当前 `conversation_id` 最近 4 轮（8 条）消息，经 `wrap_history_messages` 注入对话上下文；`intent_router.py` 结合该历史做指代消解 | 1) **仅有会话内短期滑动窗口（4 轮）记忆**；<br>2) 跨会话长期记忆、任务记忆、用户偏好记忆**完全尚未实现**；<br>3) 无记忆授权隔离与查看/删除控制机制 |
| 11 | **模型管理** | **已完成且通过测试** | `AdminModelsQuotasPage.tsx` → `ai_gateway/admin_router.py` & `quotas/admin_router.py` → `AiModelConfigService`（AES-256-GCM 加密 + `uq_ai_models_active_role` 主备唯一索引 + `net_guard` SSRF 校验 + 真实连通探针 + 审计）& `QuotaPolicyService`（Redis 缓存失效） | 1) `usage_router.py:4` 明确标注 **`GET /admin/ai-usage/stats`（用量统计看板）尚未实现**，当前仅可分页查 `/logs` 明细；<br>2) `ai_gateway/admin_router.py:21-22` 获取 IP 使用本地 `_client_ip`（`request.client.host`），**仅此一处与 `knowledge` 一处未复用**共享 `get_client_ip`（`common/deps.py:28-38`）；其余 5 个模块已复用（L-06 限定） |
| 12 | **管理后台** | **已完成且通过测试** | `AdminLayout.tsx` 下 8 个完整管理页：用户、知识库、通知、FAQ/指南、服务请求调度、模型与配额、Agent 管理、审计日志，全部有 `require_roles("ADMIN")` 后端守卫与操作审计 | 缺少 V1.1 所需的：AI 成本统计看板、模拟校园业务数据管理（课程/班级/报修/演示数据重置）界面、个人工作台监管边界配置 |
| 13 | **任务管理** | **尚未实现** | 仅存在面向人工客服处理的 `ServiceRequest`（校园服务请求工单 `SR-YYYYMMDD-NNNN`）以及 `agent_run_logs.task_id`（一次对话随机生成的 UUID，无任务状态机） | 1) **无个人任务中心（`personal_tasks`）与个人日程（`personal_schedules`）**；<br>2) 无任务状态机（`pending -> awaiting_confirmation -> running -> completed/failed/cancelled`）；<br>3) 无用户确认挂起/恢复与幂等防重机制 |
| 14 | **操作日志** | **已完成且通过测试** | 三套日志并存：`audit_logs`（管理写操作审计 + `AdminAuditPage.tsx`）、`ai_usage_logs`（Token/延迟/成本/错因流水 + `logging.py` 脱敏）、`agent_run_logs`（独立短事务提交，主链失败不丢失 + `AdminAgentsPage.tsx`） | 1) `agent_run_logs.message_id` 在 `orchestrator.py:730` **恒写为 `None`**，未回填关联助手消息 ID（助手消息 ID 在 `chat/service.py:432` 的 `done` 帧才产生，无法回填）；<br>2) IP 采集口径（L-06 限定）：`ai_gateway` 与 `knowledge` 两处后台审计 IP 未用共享 `get_client_ip`，在反向代理场景下记录的是代理内网 IP；其余 5 个模块已复用，不构成全仓 IP 采集失效 |

---

## 第三部分：现有项目验证状态与未验证边界（如实标注）

| 验证类别 | 实测结论与来源 | 未验证 / 待验证项 |
|---|---|---|
| **后端自动化测试** | **137 passed / 0 failed**（`4dab9b5` / `a0bed5e` 复跑记录，`evidence/08-testing-reports/阶段7_全链路测试报告.md#L339`；11 个测试文件含 128 个 `def test_*` 函数）。**独立复核已实跑**：`docker exec ... python -m pytest -q` 复跑得 `137 passed, 1 warning`，`--tb=no` 复跑取退出码 **0**（`review/V1.1_INDEPENDENT_REVIEW_DIFF.md` §一） | 本文件成稿时的审计会话遵守只读禁改原则，未重跑 `pytest`；独立复核已完成复跑，但未覆盖前端与端到端 |
| **32 题真实 AI 评测** | `stage7_eval_32_r2.json` 实测：**29 自动通过 / 0 失败 / 3 专项通过（Q24/Q31/Q32），有效 32/32** | 1) **独立复核未复跑 32 题评测**，上述数字沿用开发方跑批，属**未独立验证**（`review/V1.1_INDEPENDENT_REVIEW_DIFF.md` §一「未验证项」）；<br>2) Q32 真实异构模型（非同源 Backup Key）容灾因百炼账户权限/额度限制**待验证**；<br>3) 7 项官网缺口文档（独立扫描版校历/学分制等）**待 OCR 或原件补齐** |
| **前端构建与浏览器 E2E** | `tsc --noEmit` 退出码 `0`、`vite build` 通过；Playwright 三态 E2E 与各模块真机截图归档于 `docs/quality-audit/` 与 `evidence/07-feature-screenshots/` | **`npm run build` 未被独立复核复跑（未验证）**；前端**无自动化单元测试（Vitest/Jest）**；真实移动端真机触摸适配**待验证**；高并发（>10 人）真实生产压测**待验证**；真实 HTTPS 握手与浏览器实测**未执行** |
| **生产环境部署** | `docker-compose.prod.yml`、`Caddyfile`、`nginx.conf.example`、`backup.sh`/`restore.sh` 已编写完成 | 华为云/云端公网 HTTPS 与真实域名部署（G-01~G-04）尚在阶段 8 计划中，**待验证** |
