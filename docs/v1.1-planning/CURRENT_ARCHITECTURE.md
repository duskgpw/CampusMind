# CampusMind V1.0 现有系统架构分析 (`CURRENT_ARCHITECTURE.md`)

- **文档目的**：基于实际源码与配置文件，还原 CampusMind 现有（V1.0 / 阶段 7 冻结基线）真实系统架构、核心调用链、部署拓扑与优缺点评估。
- **修订记录（2026-12-11，R2 整改）**：依据 `review/V1.1_INDEPENDENT_REVIEW_DIFF.md` §2.2/§2.3（D-02/D-04/D-06/D-07、L-03/L-06）与 `V1.1_BLOCKER_RESOLUTION_MATRIX.md` G-20 修订：`tenant_id` 覆盖口径改为 **16/18** 并标注 `messages` 隔离弱点；个人查询拦截改为「命中词典/正则时确定性拒答 + 依赖 LLM 分类无二次兜底」；内置工具改为「日期时间 + 受限算术表达式」；备用模型异构容灾改为**待验证**。**架构结论方向不变**；未实跑项一律标注「未验证/待验证」。

---

## 一、现有系统总体架构图

```mermaid
flowchart TB
    subgraph Client["客户端（浏览器 SPA）"]
        Web["React 18 + TS + Vite<br/>WorkspaceLayout (/app/*) | AdminLayout (/admin/*)<br/>Zustand (authStore) + React Query + useSSEChat"]
    end

    subgraph Proxy["接入与反向代理层"]
        DevProxy["开发环境: Vite Dev Proxy (:5173 -> :8000)"]
        ProdProxy["生产环境: Caddy 2 (:80/:443 HTTPS + 静态托管 /srv/frontend)<br/>SSE 端点 flush_interval -1"]
    end

    subgraph Backend["FastAPI 模块化单体 (backend/app/main.py :8000)"]
        MW["中间件 & 横切层<br/>CORSMiddleware | X-Request-ID | AppError/Validation 统一 Envelope<br/>deps.py (JWT + Redis 黑名单/吊销 + RBAC require_roles)"]
        subgraph Routers["18 个业务 Router (/api/v1/*)"]
            RCore["Core 基础: tenants, auth, users, audit, quotas, ai_gateway"]
            RBiz["公共业务: notices, guides(FAQ/指南), tickets(服务请求), knowledge"]
            RChat["AI 对话与调度: chat/router.py, admin_agents_router.py"]
        end
        subgraph CoreSvc["AI 与异步核心"]
            Orch["AgentOrchestrator + IntentRouter + 7 个无状态 Skill"]
            RAG["KnowledgeRetriever (分类优先 + 质量门 0.58 + 全库兜底)"]
            GW["LLMGateway (PRIMARY/BACKUP 切换 + tiktoken + net_guard SSRF 防护)"]
        end
    end

    subgraph AsyncWorker["异步后台服务"]
        ARQ["ARQ Worker (app/worker.py, max_jobs=2)<br/>process_document: 解析 -> 扫描件拦截 -> 600/100 切片 -> Embedding"]
    end

    subgraph DataInfra["数据与存储层"]
        PG["PostgreSQL 16 + pgvector<br/>18 张业务表（tenant_id 覆盖 16/18）<br/>HNSW 余弦索引 (1024 维)"]
        Redis["Redis 7<br/>JWT 黑名单/吊销 | ZSET 滑窗限流 | 配额策略缓存 | 工单日序号 | ARQ 队列"]
        Disk["本地磁盘卷 (UPLOAD_DIR=/storage/uploads)"]
    end

    subgraph External["外部模型服务 (OpenAI 兼容 HTTP API)"]
        LLM["Chat LLM (PRIMARY/BACKUP)<br/>端点由管理端 DB ai_model_configs 录入<br/>异构容灾未验证 (D-07 待验证)"]
        EMB["Embedding API (百炼 text-embedding-v3)"]
    end

    Web --> DevProxy & ProdProxy
    DevProxy & ProdProxy --> MW
    MW --> Routers
    RChat --> Orch
    Orch --> RAG --> PG
    Orch --> GW
    RBiz --> PG & Redis
    RCore --> PG & Redis
    RBiz -- "写入文件 + 入队" --> Disk & Redis
    Redis -- "消费任务" --> ARQ
    ARQ --> Disk & PG & GW
    GW -- "net_guard IP绑定直连" --> LLM & EMB
```

---

## 二、核心技术调用链剖析

### 1. 认证与请求鉴权调用链
1. **登录/注册**（`backend/app/modules/auth/router.py` → `service.py`）：
   - 按 `get_client_ip(request)` 在 Redis 执行 `10 次/分钟` 滑动窗口限流（`app/common/rate_limit.py`）。
   - 注册强制 `role="STUDENT"`；登录使用 `asyncio.to_thread(verify_password, ...)` 执行 Argon2id 校验（账号不存在时执行 `_DUMMY_PASSWORD_HASH` 消除时序侧信道）。
   - 签发 HS256 JWT，载荷包含 `sub`、`role`、`tid`、`jti`、`iat`、`iat_ns`（进程内单调纳秒时间戳，解决同毫秒吊销竞态）、`exp`（24h）。
2. **受保护请求校验**（`backend/app/common/deps.py:get_current_user`）：
   - 解析 Bearer Token → 验签解码 → 查 Redis `token_blacklist:{jti}` → 查 Redis `user_revoked:{user_id}`（比较 `iat_ns <= revoked_ns` 且支持 `exempt_jti` 改密保活）→ 查 PG `users` 实时校验 `status == 'ACTIVE'` 与 `tenant_id` 一致性。
   - 管理员/教师端点额外注入 `require_roles(...)` 守卫。

### 2. AI 对话 + RAG + Agent 编排调用链（SSE 流式）
1. **前置守卫**（`chat/router.py:post_message` → `chat/service.py:precheck_message`）：
   - 在 `StreamingResponse` 启动**之前**完成会话归属校验（`conversation.user_id == user.id`）、分钟级频率限流（`QuotaService.enforce_minute_rate`）与当日配额检查（`QuotaService.enforce_daily_quota`，口径为当日 `usage_type='CHAT' AND status='SUCCESS'`）。保证超限时返回标准 HTTP 429 JSON Envelope，而非破坏 SSE 流格式。
2. **意图路由与上下文装配**（`chat/service.py:_run_chat_pipeline`）：
   - 加载最近 4 轮消息（`load_recent_messages`，8 条记录）与可选的 `guide_context_id`。
   - 调用 `intent_router.route_intent`：先过关键词/正则快速通道（含多轮短指代词旁路 `_should_bypass_quick_route`），未命中则调轻量 LLM（`usage_type="INTENT_ROUTER"`，不扣用户次数）输出 7 类意图之一与改写查询 `rewritten_query`。
   - 立即持久化用户 `Message`（防止断流丢失提问）。
3. **编排与检索**（`AgentOrchestrator`）：
   - `resolve_plan()`：`OUT_OF_SCOPE_PRIVATE` 与 `GENERAL` 走顶部确定性短路；其余意图从 `AgentRegistryService.list_enabled()` 过滤可用 Agent 并映射到内置 `BaseAgentSkill`。**降级链（L-03 补漏）**：`intent.agents` 优先 → 注册表非空但候选全被禁用则强制降级 `general`（`orchestrator.py:198-202`）→ 注册表为空才按意图兜底（`:203-206`）；随后按模式截断候选（SINGLE→1、PARALLEL→2、其他→3）。
   - 发送 `meta` SSE 帧（含 `intent_type`、`stage`、`agents`）。
   - 执行前置确定性内置工具 `run_builtin_tools()`（**日期时间 + 受限算术表达式**：AST 白名单含 `%`/`//`/`**` 与一元正负，结果上限 `1e15`、幂指数上限 100；D-04 修正，原「仅四则运算」为低估）。工具结果以 `<tool_results>` 文本注入 5 个 Skill 的 system prompt（`service.py:380` → `orchestrator.py:235,293` → `skills/base.py:31`），由模型自觉采用，无结构化约束。
   - `execute()`：单 Agent 流式直出 `citations`/`delta`；多 Agent 走 `_execute_multi_agent`（子调用使用 `_SubagentGateway` 标记 `CHAT_SUBAGENT` 不扣次，限制 `_SUBAGENT_MAX_TOKENS=320`，再由 `_master_merge` 汇总为单个 H1 且限制 `_MASTER_MAX_TOKENS=800`）。
   - 写入 `agent_run_logs`（独立 `SessionLocal()` 短事务，确保全失败抛异常时日志不回滚丢失）。
4. **落库与收尾**：
   - 保存助手 `Message`；首轮对话异步调用 `_generate_title`（`usage_type="TITLE"`，≤24 字）；发送 `done` 帧（含 `remaining_quota` 与 `agents_involved`）。
   - 客户端主动中断触发 `asyncio.CancelledError` 时，`_persist_partial()` 回滚半事务并持久化已生成的片段。

### 3. 知识库文档异步入库调用链
- `POST /api/v1/admin/knowledge/documents` → `KnowledgeService.upload_document`（校验格式/20MB 上限/SHA-256 → 写 `UPLOAD_DIR` → 落库 `PENDING` + 审计日志 → 提交事务 → ARQ `enqueue_process_document`）。
- `worker.py` (`max_jobs=2, job_timeout=600, max_tries=3`) 消费 `process_document`：置 `PROCESSING` → `parsers.extract_pages` → `detect_scanned`（均值 <20 有效字符/页直接标 `FAILED`）→ `chunk_document`（600/100 切片 + 上下文前缀）→ `LLMGateway.create_embeddings`（每批 10 条，20s 连接超时）→ 单事务先删旧切片再插入新切片并置 `READY`（同时记录 `EMBEDDING` 流水）。

### 4. 服务请求工单调用链
- 师生提交 `POST /api/v1/service-requests` → Redis `INCR` 生成 `SR-YYYYMMDD-NNNN`（碰撞唯一索引时自动回查 DB 最大序号自愈 Redis 水位重试）→ 管理员在后台指派给 `TEACHER`/`ADMIN`（`PATCH /admin/service-requests/{id}/assign`）→ 处理人更新为 `IN_PROGRESS`/`COMPLETED`/`REJECTED` 并填写 `resolution_note`（终态锁定禁止改派）。所有写操作与 `AuditService.log` 同事务提交。

---

## 三、前端架构剖析

- **路由与守卫**（`frontend/src/App.tsx`）：
  - 公开路由：`/login`、`/register`。
  - 师生工作台（`RequireAuth` + `WorkspaceLayout`）：`/app`（工作台首页）、`/app/chat`、`/app/notices`、`/app/guides`、`/app/requests`、`/app/profile`。
  - 管理后台（`RequireAuth` + `RequireAdmin` + `AdminLayout`）：`/admin/users`、`/admin/knowledge`、`/admin/notices`、`/admin/guides`、`/admin/tickets`、`/admin/models`、`/admin/agents`、`/admin/audit`。
- **状态与通信层**：
  - 鉴权状态由 Zustand `authStore.ts` 管理（`localStorage` 持久化 Token + `fetchMe()` 恢复用户信息与当日额度）。
  - 服务端数据缓存与同步使用 `@tanstack/react-query`。
  - HTTP 请求统一走 `frontend/src/api/client.ts`（自动注入 Bearer、解包 `Envelope.data`、401 自动清理跳转 `/login`、`buildUrl` 防止 `/api/api` 重复前缀）。
  - AI 流式对话走 `frontend/src/api/sse.ts` + `hooks/useSSEChat.ts`（`fetch` + `ReadableStream` + `AbortController` 支持手动停止，处理 `meta`/`citations`/`delta`/`done`/`error` 五类帧）。
  - 内容渲染使用 `SafeMarkdown.tsx`（`react-markdown` + `remark-gfm` + `rehype-sanitize` 防 XSS）。

---

## 四、部署与网络架构

- **开发环境**：`docker-compose.yml` 启动 `postgres`、`redis`、`api`、`worker`，前端以 `npm run dev` 宿主机直跑并经 `vite.config.ts` 代理 `/api`。针对本地宿主机网络策略阻断容器出站 TLS 的情况，存在过渡方案 `docker-compose.override.yml` + `scripts/tls_bridge.py`（SNI 透传）+ `.env` 中的 `NET_GUARD_ALLOW_HOSTS`。
- **生产环境**：`docker-compose.prod.yml` 采用双网络隔离：
  - `internal`（`internal: true`）：承载 `postgres`、`redis`（开启 AOF），不对外映射任何端口；
  - `web`：承载 `caddy`（80/443/443 UDP）、`api`（仅绑 `127.0.0.1:8000` 供调试或备选 Nginx）、`worker`（需访问外部 LLM API）。
  - 备选方案：`deploy/nginx.conf.example`（宿主机 Nginx + Certbot）。
  - 运维脚本：`deploy/scripts/backup.sh`、`deploy/scripts/restore.sh`。

---

## 五、现有架构的核心优势与结构性局限

### 主要优点
1. **清晰的模块化单体边界**：11 个后端模块职责内聚，Router / Schema / Service / Model 分层规范，事务边界明确（写操作+审计日志同事务提交，耗时日志使用独立短事务）。
2. **高可靠 AI 网关与安全底座**：SSRF 出站 IP 绑定校验（防 DNS 重绑定）、AES-256-GCM 密钥存储、Argon2id + 纳秒级 JWT 吊销、SSE 流前配额校验、首包 8s 无正文主备切换、XML 不可信边界沙箱均已工程化落地。**边界（D-07）**：主备切换代码路径已实现，但「备用为真实异构模型」**未验证**——端点由管理端 DB `ai_model_configs` 录入，仓库配置层无定义，现有证据仅支撑备用 qwen-plus 遇 403/429。
3. **健壮的 RAG 检索降级策略**：双阈值质量门（0.45 过滤 + 0.58 强命中短路）、按文档聚合 1:1 引用对齐、0 命中强制拒答、扫描件拦截。
4. **租户字段大面积预埋（D-06 修正为 16/18）**：18 张表中 **16 张**含 `tenant_id` 外键；例外为 `tenants`（租户根表，`tenants/models.py:14-36`）与 `messages`（无 `tenant_id`，仅经 `conversation_id` 间接归属会话租户，`chat/models.py:40-60`）。**`messages` 缺直接租户列属真实隔离弱点**：跨租户越权只能靠会话关联校验兜底，V1.1 新表必须显式带 `tenant_id`。原「全部 18 张表均带 `tenant_id`」不成立。

### 结构性局限（面向 V1.1 升级）
1. **纯公共服务定位，无个人数据空间**：所有知识库、公告、指南均属校级公共资源。个人查询拦截现状（D-02 修正）：`intent_router.py:115-116` 命中 `PRIVATE_HINTS`/`_PRIVATE_PATTERNS` 时确定性拒答且不调 LLM，但「我的考试安排/我选了哪些课」等表述会落入 `ACADEMIC` 路由；`_should_bypass_quick_route`（`:102-109,157`）在历史非空且短问句含指代词时绕过快速通道、转由 LLM 分类（`:174-189`），**无二次兜底**——即「非一刀切拦截，而是漏拦风险」。
2. **Agent 与 Tool 体系停留在“静态路由+提示词生成”层**：缺乏工具执行协议、权限校验、人机确认状态机和数据库读写闭环。**能力口径**：Skill 具备**受限只读**检索能力（`SkillContext.session` → `orchestrator.py:562-641,653-703`），但**无写能力、无 ReAct 循环**（D-03）；角色**未参与调度与工具鉴权**，仅在 `SkillContext.user` 中透传（D-05）。
3. **跨模块能力未彻底打通**：例如 `NoticeService.list_published_for_ai` / `FaqService.list_for_ai` 未被 Agent 消费；`QuotaPolicy.max_input_chars` 未动态接入对话校验（`QuotaService.get_role_policy` 已实现但零调用）；IP 采集口径不统一限于 `ai_gateway`/`knowledge` 两处 admin_router 未复用共享 `get_client_ip`（`common/deps.py:28-38`），其余 `auth`/`users`/`notices`/`guides`/`tickets` 5 个模块已复用（L-06 限定）。
