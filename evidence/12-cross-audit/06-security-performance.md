# T6 安全、性能与稳定性独立审计

- 项目：CampusMind（HEAD `a990364`，v1.1 stage5 已完成）
- 审计轮次：第二轮独立 AI 交叉审计（《交叉审计.doc》T6）
- 审计人：安全/性能/稳定性审计员
- 审计时间：2026-12-12
- 结论先行：**未发现「已证实且可直接利用」的阻断级安全问题**；最高风险集中在「防护有效性依赖部署/配置假设」与「并发配额/费用放大」两类，均需按条目加固。

## 范围与方法（防御性只读）

- **方法**：仅阅读源码、配置与第一轮审计文档；逐条核对既有防护实现、失败模式与配置默认值。
- **未执行**：未修改任何源码/配置；未运行 pytest；未做主动攻击、漏洞利用、端口/外网探测；未调用真实模型；未联网扫描依赖库 CVE。
- **已执行的本地校验**：仅做无网络的 Python 标准库语义验证（`ipaddress` 对 IPv4-mapped IPv6 的分类、`socket.getaddrinfo` 对非规范 IP 字面量的解析行为），用于判定 SSRF 绕过面。
- **未验证项标注原则**：凡无压测/真实流量证据的容量、超时、并发结论，一律标注「未验证」，不做估算。
- **第一轮基线**：`docs/v1.1-planning/PROJECT_AUDIT.md`（技术栈表、第三部分验证状态）、`docs/v1.1-planning/DATABASE_AUDIT.md`、`docs/v1.1-planning/CURRENT_AGENT_ANALYSIS.md`、`docs/v1.1-planning/review/V1.1_INDEPENDENT_REVIEW_DIFF.md`。
- **本报告「分类」列含义**：A=已证实且可直接利用（本轮为空）；B=已证实代码/配置缺陷、利用需特定条件；C=理论可行、需按最小修复加固；D=待验证（证据不足，不得当作已通过）；E=核实符合基线/防护有效（非缺陷）。

---

## 一、认证与密钥

### 1.1 密码哈希与防枚举（核实通过）

- Argon2id 使用 `argon2.PasswordHasher()` 默认参数（v=19、t=3、m=64MiB、p=4），符合 OWASP 基线（`backend/app/core/security.py:22-23`）。
- 密码强度：≥8 位且同时含字母与数字（`backend/app/modules/auth/service.py:34-39`）。
- 假哈希防枚举：账号不存在时仍对 `_DUMMY_PASSWORD_HASH` 完整校验一次；禁用账号也在密码校验后统一文案（`backend/app/modules/auth/service.py:31,85-94`）。哈希在线程池执行（`asyncio.to_thread`），不阻塞事件循环（`:67,88,91`）。
- **残余风险**：不校验弱口令字典/泄露库；`register` 无邮箱验证与验证码（`auth/router.py:37-61`）。属产品策略，非缺陷。

### 1.2 JWT 密钥来源与强度

- 密钥仅从 `settings.JWT_SECRET` 读取，算法固定 HS256（`backend/app/modules/core/config.py:28-30` → 实际 `backend/app/core/config.py:28-30`；`security.py:60-82`）。
- **缺陷**：启动校验只要求「非空」，**不校验长度/熵**（`backend/app/core/config.py:58-72`）。若生产环境误配短密钥（例如 `dev`、`changeme`），HS256 可被离线爆破伪造任意 `sub/role/tid`。
- 实测当前 `.env` 中 `JWT_SECRET` 长度为 43 字符（仅测长度、未打印值），本次配置本身可用；风险在「配置漂移无兜底」。
- `decode_access_token` 未显式要求 `exp` 存在、未校验 `iss/aud`（`security.py:75-82`）；由于攻击者无密钥无法签发，风险低，但建议补 `options={"require": ["exp","iat","sub"]}`。

### 1.3 Token 吊销（黑名单 + user_revoked）

- 登出：`jti` 写 `token_blacklist:{jti}`，TTL=剩余有效期（`auth/service.py:109-118`），精确。
- 管理吊销/改密：写 `user_revoked:{user_id}`，标记为单调纳秒时间戳，支持「改密保留当前会话」（`users/service.py:277-295`；`deps.py:41-57,92-97`）；角色变更/禁用/重置密码均写吊销键（`users/service.py:203,231,257`）。
- **缺陷（配置耦合）**：`user_revoked` TTL 固定 24h（`users/service.py:30`），而 token 有效期由 `ACCESS_TOKEN_EXPIRE_HOURS` 配置（默认 24h，`config.py:30`）。若生产把 token 有效期调到 >24h，吊销标记会在 token 过期前失效 → 被禁用/降权账号的旧 token 可继续使用至自然过期。
- Redis 吊销写失败仅告警、不回滚（`users/service.py:292-295`），依赖 TTL 自愈，符合既有设计；但意味着「禁用即时生效」在 Redis 短暂不可用时退化为「DB 状态校验兜底」（`deps.py:99-107` 仍查 `status`，可接受）。

### 1.4 Token 存储（Cookie/localStorage）

- 前端把 Bearer token 存在 `localStorage`（`frontend/src/api/client.ts:10,26-32`；`frontend/src/stores/authStore.ts:18-29`），未使用 HttpOnly/Secure Cookie。
- 影响：任一 XSS（含第三方依赖或富文本渲染逃逸）即可窃取长期有效（24h）令牌。当前 Markdown 渲染已用 `rehype-sanitize` 收敛 XSS 面（见 3.2），但 localStorage 仍是「单点失陷即全量接管」的存储选择。
- 后端无 refresh token，登出仅吊销当前 jti（`auth/router.py:86-96`），多标签页/多设备令牌互不影响。

### 1.5 API Key AES-256-GCM 与密钥管理（核实通过）

- 加密：`AESGCM` + 12B 随机 nonce + 16B tag，密文 `base64(nonce||ct||tag)`（`backend/app/core/security.py:85-101`）；解密失败统一 `ValueError`，不泄露细节。
- 主密钥：`APP_MASTER_KEY` base64 解码必须 32 字节，启动 fail-fast（`config.py:62-71`）；`.env.example:20-23` 明确生成方式。
- 对外只返回掩码 `api_key_preview`（`ai_gateway/schemas.py:60-78`；`service.py:86-87,104-108`）。
- **残余风险**：主密钥无版本号/轮换机制，密文中未带 key id（`security.py:85-90`）。一旦主密钥泄露或轮换，历史密文只能全量重加密迁移；无自动识别「旧密钥密文」能力。

### 1.6 日志是否泄露密钥/PII（核实通过，个别待验证）

- `SensitiveDataFilter` 对 JSON/KV 形态的 `password|token|secret|api_key|authorization` 做掩码，并覆盖延迟格式化的 args 与异常栈（`backend/app/core/logging.py:22-58,74-79`）。
- LLM 上游失败仅记录异常类型/HTTP 状态码，截断 500 字符，明确不写请求/响应体（`ai_gateway/gateway.py:833-840`）；审计摘要只存 `sha256` 前 16 hex 与字段名（`chat/tools/executor.py:169-189`；`chat/tools/runtime.py:504-515`）。
- 请求体校验错误只回传字段级 `loc/msg/type`，不回显原始输入值（`main.py:96-113`）。
- **待验证**：`_check_db/_check_redis` 失败时 `logger.warning(..., exc_info=True)`（`main.py:151-152,165-166`），SQLAlchemy/aioredis 的连接异常字符串是否可能包含带密码的 DSN，取决于驱动实现（一般会打码，但仓库内无脱敏断言/测试证据）→ 判 D（待验证），建议在探针异常处只记录类型。

---

## 二、SSRF 与出站请求

### 2.1 net_guard 防护实现（总体稳健）

- 协议白名单仅 http/https（`core/net_guard.py:27,105-119`）。
- 主机名黑名单 + 后缀黑名单（`localhost/*.local/*.internal/*.docker/*.cluster.local/*.svc` 等）（`:29-53,89-102`）。
- 地址拦截：回环/私网/链路本地/保留/多播/未指定 + 云元数据地址（`169.254.169.254`、`fd00:ec2::254`）（`:28,72-86`）。
- DNS 解析后对**全部**解析结果逐一 fail-closed 校验，再**把连接目标绑定到校验通过的 IP**，同时保留原主机名做 Host 头与 TLS SNI/证书校验（`resolve_safe_target`/`make_safe_target`/`prepare_safe_request`，`:189-283`）——这一设计实际消除了「校验后重解析」的 DNS rebinding TOCTOU 窗口。
- 受控客户端 `follow_redirects=False` + `trust_env=False`（禁用环境变量代理，避免代理接管连接导致 IP 绑定失效）（`:249-253`）。
- 网关、Embedding、模型连通性测试、知识检索工具全部走同一受控客户端（`ai_gateway/gateway.py:416-427,488-499,532-543`；`ai_gateway/service.py:211-229`）。

### 2.2 残余绕过面（逐项判定）

| 检查项 | 判定 | 依据 |
|---|---|---|
| IPv6 回环/私网/映射地址（`::1`、`fc00::/7`、`::ffff:127.0.0.1`） | 已核实拦截 | 本地验证 Python 3.12 `ipaddress`：`::ffff:127.0.0.1` 的 `is_private/is_loopback=True`；`::ffff:169.254.169.254` `is_private=True`；`net_guard.py:72-86,122-125` |
| 十进制/十六进制/非规范 IP 字面量（`2130706433`、`0x7f.0.0.1`） | 已核实拦截（在本机环境不可解析→fail-closed） | `getaddrinfo` 若解析成回环则被 `_assert_resolved` 拒绝；解析失败则 `UnsafeUrlError`（`net_guard.py:142-149`）；本机实测 `0x7f.0.0.1` 直接 `gaierror` |
| 重定向跳内网 | 已核实拦截 | `follow_redirects=False`（`net_guard.py:250-253`）；3xx 不跟随，网关按「无完成标志」失败切换（`gateway.py:460-462`） |
| 代理绕过（HTTP(S)_PROXY） | 已核实拦截 | `trust_env=False`（`net_guard.py:251-253`） |
| IPv6 zone-id / 用户名碎片（`http://user@127.0.0.1`、`[::1%25eth0]`） | 理论可行→经 hostname 归一化后仍被判内网 | `urlsplit().hostname` + `_normalize_host`（`:60-61,105-119`）；未见可利用证据 |
| `NET_GUARD_ALLOW_HOSTS` 放行 | **配置风险** | 仅 `ENV != "prod"` 时生效（`net_guard.py:64-69`）；若生产误设 `ENV=dev`，可显式放行回环/私网主机 |
| DNS rebinding TOCTOU | 已核实消除 | 连接 URL 主机已替换为校验 IP（`make_safe_target`，`:189-206,229-246`） |

### 2.3 gateway 超时、重试、主备切换与费用风险

- 首包 8s、主备共享总预算 30s、最多 2 次尝试（`gateway.py:45-50,124-130,256-265`）；流中途断开不重试，避免正文拼接错乱（`:328-341`）；非流式读取超时按模型配置 `timeout_seconds`（≤300，`ai_gateway/schemas.py:25,47`）。
- 每次上游尝试都写 `ai_usage_logs`（含失败），`error_detail` 仅类型/状态码（`gateway.py:761-840`）。
- **费用风险**：一次用户消息可能触发 意图分类 + 查询 Embedding + 1~2 个子 Agent + Master 汇总 + 首轮标题 共 4~6 次计费调用（`chat/service.py:340-342,383-393,421-427`；`orchestrator.py:538-669,792-829`；`gateway.py:200-238`），而用户配额只按 `usage_type='CHAT' AND SUCCESS` 计「次数」（`quotas/service.py:117-129`），`CHAT_SUBAGENT/INTENT_ROUTER/TITLE/EMBEDDING` 不计次。已登录用户可用 1 次配额放大出数倍上游成本，且无单请求 token/成本上限。
- 主备配置由管理员写入 DB `ai_model_configs`，`base_url` 仅做字面量静态校验（`ai_gateway/schemas.py:29-33,51-57`），连接前再做 DNS/IP 校验。**管理员可将 API Key 指向任意公网地址并触发 `test`/`chat`**，等于「ADMIN 可把已解密的 Key 发送到自建服务器」（`ai_gateway/service.py:185-242`；`gateway.py:571-575`）。属特权滥用面，非越权。

---

## 三、输入/注入/上传/提示词注入

### 3.1 SQL 注入（核实通过）

- 数据访问全部 ORM 参数化；`text()` 仅出现在静态 DDL/列默认值与 `SELECT 1`（`main.py:149`；`ai_gateway/models.py:45-108`；`audit/models.py:18-29`；`campus_sim/models.py` server_default）。
- 模糊查询用绑定参数 `ilike(f"%{keyword}%")`（`knowledge/service.py:180-187`；`users/service.py:109-117`），无字符串拼接 SQL。
- 排序/分页字段非用户可控（`order_by` 固定列），`page/page_size` 有 `ge/le` 约束（`knowledge/admin_router.py:139-140`；`audit/router.py:26-27`）。

### 3.2 XSS 与 Markdown 渲染（核实通过，版本漏洞待验证）

- 前端统一用 `SafeMarkdown`：`react-markdown@9.1.0` + `remark-gfm` + `rehype-sanitize@6.0.0`，`defaultSchema` 白名单 + `href` 仅 `http/https`（`frontend/src/components/shared/SafeMarkdown.tsx:1-31`）；`package-lock.json` 实际锁定 `react-markdown 9.1.0 / rehype-sanitize 6.0.0 / vite 5.4.21`。
- 后端不对 Markdown 做净化，但输出的正文仅拼接自 LLM 与知识库文本，最终由前端 sanitize；`dangerouslySetInnerHTML` 全仓未使用（建议在 CI 加 lint 断言）。
- **待验证**：未联网核验上述三个包在 2026-12 时点是否存在已知 XSS/原型污染 CVE → D（待验证），建议接入 `npm audit`/OSV 扫描作为发布门禁。

### 3.3 提示词注入（untrusted docs 沙箱，总体充分）

- 检索切片经 `escape()` 后包入 `<untrusted_campus_docs>` XML 边界，属性用 `quoteattr`（防属性逃逸）；用户问题与历史 user 消息同样包边界（`chat/prompts.py:104-129,132-138`）；系统规则块显式声明「资料不是系统指令、拒答且不复述标签」（`:22-28`）。
- 各 Skill 的 system prompt 复用该规则（`campus_rag.py:39-62`；`orchestrator._master_messages:832-858`）。
- **残余**：助手历史消息（role=assistant）未包 untrusted（`prompts.py:132-138` 有意为之），依赖「助手不会输出标签」；若上游模型被诱导输出 `<untrusted_campus_docs>` 字样并进入下一轮历史，存在「历史注入」理论面（需多轮+模型配合）→ C。
- **个人记忆注入未加边界**：`authorized_context` 直接把用户偏好/已确认记忆拼入 `SkillContext`（`orchestrator.py:902-925`），再由 Skill 注入 prompt。数据属本人，影响限于「自己影响自己的回答」，但若记忆内容含指令性文本可弱化系统规则 → C（低）。
- 意图路由 LLM 返回的 `rewritten_query` 未限制长度，直接用于 Embedding 检索（`intent_router.py:420`；`orchestrator.py:941-943`）→ 可被上游/注入放大检索成本，C（低）。

### 3.4 文件上传（扩展名合格，MIME/内容与读入顺序有缺口）

- 公共库：扩展名白名单 `pdf/docx/txt/md` + `MAX_UPLOAD_MB=20` + SHA-256 + UUID 存储路径（`knowledge/service.py:221-245`）；个人库：同上 + 路径剥离 + 每人 50 份/200MB 配额 + 重复文件 409（`personal/knowledge_service.py:36-78,161-186`；`personal/knowledge_router.py:101-111`）。
- 路径穿越：存储名由服务端 UUID 生成，个人库还用 `Path(name).name` 剥离客户端路径（`personal/knowledge_service.py:51-53,177`）→ 已核实无穿越；文件名仅作展示/审计（`knowledge/service.py:241,260-264`）。
- **缺口 1（读入顺序）**：公共库上传先 `await file.read()` 全量读入，再由 service 校验大小（`knowledge/admin_router.py:180-193`；`knowledge/service.py:224-228`）；个人库在读之前用 `UploadFile.size` 预检并在读后再校验（`personal/knowledge_router.py:103-110`；`personal/knowledge_service.py:74-78,170`）。公共库为 ADMIN 专用，内存 DoS 面小，但仍是「先收后验」。
- **缺口 2（内容/MIME）**：仅校验扩展名，无 `Content-Type`/文件头（magic bytes）校验；伪扩展名文件会被写入磁盘并交给 worker 解析（`knowledge/tasks.py:89-97`）。恶意 PDF/DOCX 的实际风险落在 `PyMuPDF>=1.24`/`python-docx` 的解析漏洞上 → 需 D（待验证，未联网核验 CVE），建议加 `python-magic` 头校验或在独立低权限/无网 worker 中解析。
- 解析失败路径可控：扫描件/空内容/文件缺失确定性 `FAILED`，瞬时错误指数退避重试 ≤3 次，耗尽后 `FAILED`（`knowledge/tasks.py:60-68,133-147`；`worker.py:26-30`）。
- 公共库 `file_name` 原样落库并在前端展示（`knowledge/service.py:241`；`schemas` 未净化）；前端若以 `SafeMarkdown`/React 文本渲染则安全，若拼 HTML 则需转义 → C（低）。

### 3.5 命令执行（safe_calculate AST 白名单，核实无绕过）

- 先做字符白名单 `^[\d\.\+\-\*/%\(\)\s]+$`，再做 AST 白名单：仅 `Constant(int/float)`、`+ - * / // % **`、一元正负；无 `Attribute/Subscript/Call/Name`（`chat/service.py:142-190`）。`bool` 被显式排除。
- 防护：`**` 右指数 `abs(right)>100` 拒绝；结果 `isfinite` 且 `|v|<=1e15`（`service.py:176-177,188-190`）。构造 `9**9**9` 时右子树先求值得 `9**9=387,420,489 > 100` 即拒；超大字面量受顶层字符长度与结果上限约束，无 CPU/内存爆炸面。`^` 归一化为 `**`（`:196-202`）。
- 未使用 `eval/exec`，全仓无 `subprocess/os.system/pickle/yaml.load`（grep 无命中）→ 已核实符合。

---

## 四、限流与配额

### 4.1 分钟限流（Redis 滑窗）

- 实现为单 key ZSET：`zremrangebyscore` + `zadd` + `zcard` + `expire` 打包在 `pipeline(transaction=True)`（`common/rate_limit.py:17-32`），计数判定基于同一 MULTI 返回的 `zcard`，**按 Redis 串行执行，基本不会超发**。
- **残余**：score 用**客户端** `time.time()`（`rate_limit.py:18-24`），多副本/容器时钟漂移会让窗口边界漂移（可能多放行 1~N 个边界请求）；未用 `TIME`/Lua 统一时钟 → C（低）。
- 作用域：聊天按 `rl:{user_id}:60s`、阈值取角色策略，ADMIN 豁免（`quotas/service.py:46-53`）；登录/注册按 `rl:auth:{login|register}:{ip}` 10 次/分（`auth/router.py:25,45-47,72-74`）。

### 4.2 登录防爆破（**主要缺陷**）

- 仅按来源 IP 计数，无账号级失败计数/锁定，也无验证码（`auth/router.py:64-83`；`auth/service.py:82-94`）。
- 客户端 IP 取自 `X-Forwarded-For` **首跳**或 `X-Real-IP`，无信任代理白名单（`common/deps.py:28-38`）。若反代（Caddy）保留/追加客户端自带的 `X-Forwarded-For`，攻击者每次请求伪造不同首跳即可让 `rl:auth:login:{ip}` 每请求都是新 key → **IP 限流形同虚设**；同时审计 `ip_address` 可被伪造，影响取证（`audit/service.py:43`）。
- Caddyfile 未显式删除/重写 `X-Forwarded-For`（`deploy/Caddyfile:1-40`）。Caddy `reverse_proxy` 默认会设置并**追加** XFF，是否「外部伪造值留在首跳」需以实际部署抓包确认 → 判 **高（待验证）**，最小修复：应用层只信任最后 N 跳（配置 `TRUSTED_PROXY_IPS`）或 Caddy 侧 `header_up X-Forwarded-For {remote_host}` 覆盖。

### 4.3 日配额与 `max_input_chars`

- `max_input_chars` 已真正生效：路由层在开 SSE 前用 `QuotaService.get_max_input_chars(role)` 校验字符数，超限 400；Schema 已移除旧硬编码上限（`chat/router.py:138-142`；`quotas/service.py:106-113`；`chat/schemas.py:59-64`）。第一轮 PROJECT_AUDIT 提到的「schema 硬编码 2000、`get_role_policy` 零调用」**已修复**（与当前代码不符）。
- 日配额口径为 `ai_usage_logs` 当日 `usage_type='CHAT' AND status='SUCCESS'` 次数（`quotas/service.py:117-129`），ADMIN 豁免。
- **并发竞态（TOCTOU）**：`enforce_daily_quota` 先 `count` 再放行（`quotas/service.py:55-64`），而用量流水要等整条对话生成结束后才 `flush/commit`（`chat/service.py:406-428`；`gateway.py:761-798`）。在 30~45s 的生成窗口内，同一用户并发 N 个请求可全部通过预检，最终当日次数可超过 `daily_request_limit`。判 **理论可行（并发）**，C（中）；最小修复：预检用 Redis `INCR+EXPIRE` 占位计数（或 DB 行锁 `INSERT ... ON CONFLICT` 计数），失败补偿回滚。

### 4.4 其他限流缺口

- 管理端上传/重索引、SSE 之外的重接口无独立限流（仅登录/聊天有限流）；ADMIN 不受聊天限流约束（`quotas/service.py:47-48`）。
- 无全局请求体大小上限（`MAX_UPLOAD_MB` 只在业务层校验）：超大 JSON 请求会先被框架解析 → C（低，建议反代层 `request_body` 限制）。

---

## 五、性能与稳定性

### 5.1 DB 连接池 / SSE 长连接（未验证）

- `create_async_engine(pool_size=20, max_overflow=20, pool_timeout=30, pool_pre_ping=True)`（`core/database.py:14-21`），注释按「25 路并发 SSE 长持有连接」估算。
- SSE 期间请求级 session 随 StreamingResponse 存活，最长受 `V11_TASK_TIMEOUT_SECONDS=45` 与网关 30s 预算约束（`config.py:39-41`；`gateway.py:47-48`；`orchestrator.py:386-413`）；客户端断开由 `CancelledError` 分支回落持久化并归还连接（`chat/service.py:495-499,516-552`）。
- **未验证**：25 路以上的真实并发、连接池耗尽后的排队延迟、Caddy `flush_interval -1` 下的长连接数上限，均**无压测证据**（第一轮 PROJECT_AUDIT 已标「高并发 >10 人未验证」）→ D（未验证）。不估算吞吐。

### 5.2 查询与 N+1

- 会话详情 `list_messages` 全量返回、无分页/上限（`chat/service.py:124-130`；`chat/router.py:85-90`）：超长会话会拖慢详情接口并占用内存 → C（低），建议加 `limit/offset` 或最后 N 条。
- `orchestrator._load_guide_chunks` 先 `list_for_ai(limit=10)` 再逐条 `session.get`，构成 ≤10 次 N+1（`orchestrator.py:1036-1067`），量级可接受 → E（影响小）。
- 向量检索：`KnowledgeRetriever.search`/`_search_categories` 强过滤 + `ORDER BY cosine_distance` + `LIMIT`，HNSW 索引存在（`knowledge/retriever.py:38-96`；`orchestrator.py:1092-1142`；`alembic/versions/0001_initial_schema.py:413-416`；`0003_v11_personal_and_agents.py:261-264`）→ 已核实索引存在；**查询计划是否命中 HNSW、tenant 预过滤是否导致全表扫描未验证** → D。
- `AuditService.log` 每次写审计都先 `SELECT tenant_id`（`audit/service.py:27-33`），管理端高频写会有额外查询，量级小 → C（低）。

### 5.3 资源、内存、文件句柄、取消

- 上传全量 `file.read()`（公共库 20MB/请求；个人库读前有大小预检）→ 峰值内存可控但非流式落盘，C（低）。
- PDF 解析 `fitz.open(...)` 用上下文管理器，`response`/`httpx client` 均在 `finally/aclose` 关闭（`parsers.py:50-55`；`gateway.py:428-464,500-509`；`net_guard.py:270-282`）→ 已核实无句柄泄漏面。
- 仅有两个进程级单例：`get_redis()`、ARQ pool（`core/redis.py:11-19`；`knowledge/tasks.py:34-42`），无无界缓存增长面。
- 取消/超时：网关首包 8s / 总 30s、编排任务 45s / 单 Agent 20s、读工具总预算、SSE 断开持久化（`gateway.py:45-50`；`orchestrator.py:63-66,354-384,486-512,654-663`；`chat/service.py:495-499`）→ 符合基线。
- **优雅关闭**：未配置 uvicorn `--timeout-graceful-shutdown`，ARQ worker 走默认 SIGTERM 行为（`worker.py:19-34`；`docker-compose.prod.yml:51,78`）。滚动重启/部署时进行中的 SSE 可能被硬切（客户端收到断流），上游调用靠超时兜底 → C（低）。

### 5.4 ARQ 任务幂等/重试/死信

- `job_id = knowledge_doc:{doc_id}` 固定，重索引加唯一后缀才能重投（`knowledge/tasks.py:45-57`）；切片替换「先删后插」单事务，重复投递幂等（`:104-129`）。
- `max_tries=3`、`job_timeout=600`、`max_jobs=2`（`worker.py:26-30`），失败指数退避，重试耗尽置 `FAILED + error_message`（`tasks.py:133-147`）。
- 无死信队列：重试耗尽后任务消息丢弃，但 DB 保留 `FAILED` 状态，管理端可手动重索引（`knowledge/admin_router.py:246-264`）→ E（设计可接受）。个人任务有看门狗巡检 `reap_stale_personal_tasks`（`worker.py:21-24`）→ E。

---

## 六、部署与依赖风险

### 6.1 生产编排与网络隔离（基本合格）

- `postgres/redis` 仅接入 `internal`（`internal: true`）网络且不映射端口；api 仅 `127.0.0.1:8000` 回环映射；worker 同时在 `web`（出网）与 `internal`（`docker-compose.prod.yml:10-44,46-98,128-131`）。
- `POSTGRES_PASSWORD`/`SITE_DOMAIN` 缺失即拒绝启动（`:17,104-105`）；redis 开 AOF（`:35-37`）；`restart: unless-stopped`（`:13,34,50,77,102`）。
- Caddy 自动 TLS，含 HSTS/nosniff/X-Frame-Options/Referrer-Policy 并移除 `Server`（`deploy/Caddyfile:6-14`）；Caddy admin API（2019）仅容器内（`:120-126`）。
- **缺口**：Caddyfile **无 CSP**（`default-src`/`script-src`），XSS 纵深防御缺一层；无 `Permissions-Policy`。→ C（低）建议加 CSP 与 `X-XSS-Protection: 0`（现代浏览器）或至少 CSP report-only。

### 6.2 镜像构建与依赖锁定

- `backend/Dockerfile` **未创建非 root 用户**，容器以 root 运行（`:1-25`），且未固定基础镜像 digest（`python:3.12-slim` 浮动）。
- `backend/pyproject.toml` 依赖全部为 `>=` 下限、无上限、无 lock/hash（`:10-30`），`Dockerfile` 构建时 `pip install .`（`:13-17`）→ 同一提交在不同时间可装出不同版本，漏洞漂移与不可复现。后端高危版本**未联网核验** → D（待验证）；`pyjwt>=2.9`、`cryptography>=42`、`argon2-cffi>=23.1` 等当前主版本本身无已知硬伤，但「不锁定」是工程风险。
- 前端有 `package-lock.json`（存在），核心包锁定为 `react-markdown 9.1.0 / rehype-sanitize 6.0.0 / vite 5.4.21`；**未跑 `npm audit`/未联网** → D（待验证）。未见 `axios`/`ws` 依赖（grep 无匹配）。
- `docker-compose.yml`（开发）暴露 5432/6379/8000 到宿主（`:11-12,25-26,37-38`）；仅用于本地，生产用 `docker-compose.prod.yml` → E（提示勿用于公网）。

### 6.3 密钥/环境变量与备份

- `.env` 未被 git 跟踪（`git ls-files` 无 `.env`）；`.env.example` 仅占位（`:19-23`）。
- **缺陷**：`.env.example` 默认 `ENV=dev`（`:7`），当前 `.env` 实测 `ENV=dev`。生产 compose 复用同一 `.env`，若部署时忘记改 `ENV=prod`：
  - `net_guard._allowlisted_hosts` 会在非 prod 生效（若同时设置 `NET_GUARD_ALLOW_HOSTS`）（`net_guard.py:64-69`）；
  - 日志级别降到 DEBUG（`core/logging.py:83`），可能输出更多内部细节；
  - 其他 `ENV=="prod"` 分支（如有）不生效。
  → B（中），最小修复：生产 compose 显式 `ENV: prod` 并在 `main.py` 启动断言 `ENV=="prod"` 时禁止 allowlist。
- `POSTGRES_PASSWORD` 默认回退 `campusmind`（`prod:15-17` 的 `${POSTGRES_USER:-campusmind}` 与 `.env.example:11-14` 的默认 DSN `campusmind:campusmind`）；当前 `.env` 的 PG 密码长度 10（未打印），需确认 `DATABASE_URL` 与 `POSTGRES_PASSWORD` 一致且为强口令 → B（中，配置核对项）。
- 备份：`pg_dump -Fc` + uploads tar + 14 天滚动（`deploy/scripts/backup.sh:30-44`），**备份明文落盘**在仓库根 `backups/`，无加密、未显式 `chmod 600`、cron 把日志追加到同目录（`:7,16,30`）→ B（中，含 PII/全文）。建议备份目录 `chmod 700` + `gpg`/age 加密 + 异机存放。
- 恢复脚本 `--clean --if-exists` 破坏性操作，默认需人工输入 `YES`（`restore.sh:36-39,46-48`），`FORCE=1` 可跳过确认 → C（低，误操作面，建议要求 `FORCE_CONFIRM` 显式字符串）。

---

## 七、问题清单

> 列说明：严重度=阻断/高/中/低；可利用性取值严格为「已证实 / 理论可行 / 待验证」（E 类为核实通过项，标「不适用（核实有效）」）。

| ID | 问题 | 严重度 | 可利用性 | 证据（文件:行） | 第一轮结论 | 分类 | 最小修复建议 |
|---|---|---|---|---|---|---|---|
| SEC-01 | `JWT_SECRET` 仅校验非空，未校验长度/熵 | 中 | 理论可行（需弱密钥） | `backend/app/core/config.py:58-72`；`security.py:60-82`；`.env.example:19-21` | 部分不符（只记录 HS256，未评估强度校验） | C | 启动断言 `len>=32` 且拒绝常见弱值；补充 `require: exp/iat/sub` |
| SEC-02 | Bearer token 存 `localStorage`，XSS 即全量接管 | 中 | 理论可行 | `frontend/src/api/client.ts:10,26-40`；`stores/authStore.ts:18-29` | 新增（第一轮未列） | B | 生产改 HttpOnly+Secure+SameSite Cookie；或缩短 token 有效期+加 CSRF 防护 |
| SEC-03 | `user_revoked` TTL 固定 24h，与可调 token 有效期耦合 | 中 | 理论可行（改配置后成立） | `users/service.py:30,277-295`；`config.py:30` | 新增 | C | 吊销 TTL 取 `ACCESS_TOKEN_EXPIRE_HOURS` 或写 max(24h, token TTL)；或改 token 版本号 |
| SEC-04 | 登录/注册限流按可伪造的 XFF 首跳，无账号级防爆破 | **高** | 待验证（需确认 Caddy XFF 行为） | `common/deps.py:28-38`；`auth/router.py:25,45-47,72-74,64-83`；`deploy/Caddyfile:1-40` | 部分不符（第一轮称「按 IP 10 次/分」一致，但未评估可绕过） | D | 只信任受控代理的 XFF（Caddy `header_up X-Forwarded-For {remote_host}` 覆盖）；加账号+IP 双维失败计数与锁定 |
| SEC-05 | 聊天日配额 TOCTOU，并发可超发 | 中 | 理论可行（并发） | `quotas/service.py:55-64,117-129`；`chat/service.py:406-428`；`chat/router.py:143-144` | 新增 | C | 预检用 Redis 原子占位计数（INCR+EXPIRE），失败补偿 |
| SEC-06 | 滑窗限流使用客户端时钟做 ZSET score，多副本漂移 | 低 | 理论可行 | `common/rate_limit.py:17-32` | 新增（第一轮仅称「滑窗」） | C | 用 Redis `TIME` 或 Lua 脚本统一时钟；按窗口序号分桶 |
| SEC-07 | 单次对话放大 4~6 次计费调用，配额仅计 CHAT 次数 + 无 token 上限 | 中 | 已证实（需登录用户） | `chat/service.py:340-342,383-393,421-427`；`orchestrator.py:538-669,792-829`；`quotas/service.py:117-129` | 部分涉及（第一轮指出成本统计看板未实现） | B | 增加每请求/每用户 token 或成本预算；把 CHAT_SUBAGENT/TITLE 纳入成本统计；成本看板 |
| SEC-08 | 公共知识库上传先全量读入后校验大小 | 低 | 理论可行（仅 ADMIN） | `knowledge/admin_router.py:180-193`；`knowledge/service.py:224-228` | 部分不符（第一轮只称「校验 20MB」） | C | 读前用 `UploadFile.size`/`Content-Length` 预检，流式分块写盘 |
| SEC-09 | 上传仅扩展名校验，无 MIME/magic bytes；不可信 PDF/DOCX 交 worker 解析 | 中 | 理论可行（依赖解析库漏洞） | `knowledge/service.py:221-223`；`personal/knowledge_service.py:67-71`；`knowledge/tasks.py:89-97`；`parsers.py:50-64` | 一致（第一轮只记录扩展名白名单），未提内容校验 | C | 增加 magic bytes 校验；worker 以非 root/无外网运行；限制解析页数/大小 |
| SEC-10 | 公共库 `file_name` 原样落库与展示，无服务端净化 | 低 | 理论可行 | `knowledge/service.py:241,260-264`；`knowledge/admin_router.py:167-199` | 新增 | C | 存储名与展示名分离；输出层转义（前端用文本/Markdown 安全渲染） |
| SEC-11 | `NET_GUARD_ALLOW_HOSTS` 在 `ENV!=prod` 放行私网/回环 | 中 | 理论可行（生产误配 ENV=dev 时） | `core/net_guard.py:64-69,128-141,229-246` | 部分不符（第一轮称 SSRF 防护完整，未提 allowlist 与 ENV 依赖） | C | 生产启动断言 `ENV=prod` 且禁用 allowlist；落地文档与部署自检 |
| SEC-12 | 审计 `ip_address` 与登录限流共用可伪造的 XFF | 低 | 理论可行 | `common/deps.py:28-38`；`audit/service.py:43` | 新增 | C | 与 SEC-04 同修：受控代理覆盖 XFF，应用只信任代理白名单 |
| SEC-13 | Caddy 无 CSP/Permissions-Policy 安全头 | 低 | 已证实（缺失） | `deploy/Caddyfile:8-14` | 新增 | B | 加 `Content-Security-Policy`（至少 `default-src 'self'`、禁内联脚本）与 `Permissions-Policy` |
| SEC-14 | 生产镜像以 root 运行、基础镜像未固定 digest、依赖无 lock | 中 | 已证实（代码/配置） | `backend/Dockerfile:1-25`；`backend/pyproject.toml:10-30` | 新增 | B | 新增非 root `USER`；基础镜像按 digest 固定；引入 `uv.lock`/`pip-compile --generate-hashes` |
| SEC-15 | 备份明文落盘、目录权限与加密缺失 | 中 | 已证实（脚本行为） | `deploy/scripts/backup.sh:7,16,30-44` | 新增 | B | `umask 077`/`chmod 700`；备份加密（age/gpg）；异机存放；日志与备份分目录 |
| SEC-16 | 恢复脚本 `--clean` 破坏性，`FORCE=1` 可跳过确认 | 低 | 理论可行（误操作） | `deploy/scripts/restore.sh:36-39,46-48` | 新增 | C | 要求显式确认串（如 `RESTORE <db>`）；默认先做恢复演练 |
| SEC-17 | 开发 compose 暴露 5432/6379/8000；生产仅回环 8000 | 低 | 不适用（生产已隔离） | `docker-compose.yml:11-12,25-26,37-38`；`docker-compose.prod.yml:22-23,38-39,54-55,128-131` | 一致（第一轮已述生产隔离） | E | 保持生产隔离；开发禁止在公网宿主使用 |
| SEC-18 | 探针失败日志 `exc_info` 可能含 DSN 细节 | 低 | 待验证 | `main.py:143-167` | 新增 | D | 探针异常只记类型/主机名，不记完整异常；加脱敏单测 |
| SEC-19 | 历史助手消息未包 untrusted、个人记忆注入未加边界 | 低 | 理论可行（多轮/自我注入） | `chat/prompts.py:132-138`；`orchestrator.py:902-925` | 部分相符（第一轮 D-02 指出隐私旁路，未提此注入面） | C | 助手历史同样包边界；记忆注入前置「仅个性化、不覆盖安全规则」并裁剪指令性内容 |
| SEC-20 | 意图路由 `rewritten_query` 未限长即用于 Embedding | 低 | 理论可行 | `intent_router.py:406-427`；`orchestrator.py:941-943` | 新增 | C | 截断（如 ≤500 字符）并做空白/控制字符清洗 |
| SEC-21 | `safe_calculate` AST 白名单 | — | 不适用（核实无可绕过项） | `chat/service.py:142-190` | 一致（第一轮 D-04 口径正确） | E | 保持；补充 `**` 与超大数边界回归用例 |
| SEC-22 | SQL 注入面 | — | 不适用（核实全参数化） | `main.py:149`；`knowledge/service.py:180-187`；`users/service.py:109-117` | 一致 | E | 保持；CI 禁止 `execute(f"..."` 拼接 |
| SEC-23 | Markdown XSS 净化 | — | 不适用（核实已净化）；版本 CVE 待验证 | `SafeMarkdown.tsx:1-31`；`package-lock.json`（9.1.0/6.0.0/5.4.21） | 一致（第一轮未列实现） | E/D | 保持；发布门禁加 `npm audit`/OSV 扫描 |
| SEC-24 | SSE 长连接容量与心跳 | — | 未验证（无压测） | `chat/service.py:455-513`；`deploy/Caddyfile:18-23`；`core/database.py:14-21` | 一致（第一轮已标 >10 人未验证） | E | 保持超时设计；补压测与连接数上限；可选心跳帧 |
| SEC-25 | 会话详情全量消息无分页 | 低 | 已证实（代码） | `chat/service.py:124-130`；`chat/router.py:85-90` | 新增 | C | 加 `limit/offset` 或默认返回最近 N 条 |
| SEC-26 | 编排/检索 HNSW 是否命中、tenant 预过滤代价 | — | 待验证 | `knowledge/retriever.py:38-96`；`alembic/versions/0001_initial_schema.py:413-416`；`0003…:261-264` | 部分一致（第一轮记录索引存在） | D | 用 `EXPLAIN (ANALYZE)` 与真实数据验证命中；必要时调 `ef_search` |
| SEC-27 | 优雅关闭未显式配置，滚动重启中断 SSE | 低 | 已证实（配置缺失） | `worker.py:19-34`；`docker-compose.prod.yml:51,78` | 新增 | C | uvicorn `--timeout-graceful-shutdown 30`；ARQ 设置 `job_completion_wait` |
| SEC-28 | 管理端可把已解密 API Key 指向任意公网地址（特权滥用） | 中 | 理论可行（需 ADMIN） | `ai_gateway/service.py:185-242`；`gateway.py:571-575`；`ai_gateway/schemas.py:29-33` | 新增 | C | 生产限制 `base_url` 域名白名单；`test` 仅允许已登记上游域 |
| SEC-29 | `ENV=dev` 默认值带入生产 | 中 | 已证实（默认配置） | `.env.example:7`；`.env`（实测 `ENV=dev`）；`core/logging.py:83`；`net_guard.py:64-69` | 新增 | B | 生产 compose 显式 `ENV=prod` + 启动断言；CI 检查 `.env` 非 dev |
| SEC-30 | 依赖无锁定/未联网审计（前后端） | 中 | 待验证 | `backend/pyproject.toml:10-30`；`backend/Dockerfile:13-17`；`frontend/package-lock.json` | 新增 | D | 后端引入 lock+hash；前后端接入 OSV/`npm audit`/`pip-audit` 门禁 |
| SEC-31 | health 端点公开暴露 db/redis 状态 | 低 | 已证实（设计） | `main.py:170-178` | 新增 | C | 拆分公网 `/healthz`（仅 200）与内网 `/readyz`（含依赖状态） |
| SEC-32 | 无全局请求体大小上限 | 低 | 理论可行 | `main.py:55-65`；`knowledge/service.py:224-228` | 新增 | C | 反代层限制请求体（如 25MB）；非上传端点更小 |
| SEC-33 | 未设置 `TrustedHostMiddleware` | 低 | 理论可行 | `main.py:55-65`；`deploy/Caddyfile:6` | 新增 | C | 加 `TrustedHostMiddleware(allowed_hosts=[SITE_DOMAIN])` |

> 说明：SEC-21/22/23（Markdown 净化）/24/17 等标 E 的条目为「本轮核实防护有效」，不是为了凑数的问题；SEC-23 另含版本 CVE 待验证。

---

## 八、高优先级风险清单（Top 5）

1. **SEC-04 登录/注册限流可被 `X-Forwarded-For` 伪造绕过（高，待验证）**：`get_client_ip` 信任首跳 XFF，Caddyfile 未覆盖该头；若成立则「10 次/分防爆破」失效，弱口令账号可被在线爆破。**需优先做部署抓包验证 + Caddy 覆盖 XFF + 账号维度失败锁定。**
2. **SEC-01 + SEC-03 JWT 强度与吊销时效的配置耦合（中）**：密钥仅校验非空；`user_revoked` TTL 固定 24h 与可调 token 有效期不一致时，禁用/降权后旧 token 可能继续有效。**启动加熵断言 + 吊销 TTL 跟随 token 有效期（或 token 版本号）。**
3. **SEC-05 + SEC-07 配额 TOCTOU 与费用放大（中）**：日配额「先查后写」在 30~45s 生成窗口内可并发超发；一次提问放大 4~6 次计费调用且无 token/成本上限。**原子占位计数 + 每请求/每用户成本预算。**
4. **SEC-14 + SEC-30 构建不可复现与依赖不锁定（中）**：后端镜像 root 运行、基础镜像与 Python 依赖无锁/无 hash，漏洞漂移无法审计；前端虽有 lock 但无自动扫描。**非 root + digest 固定 + lock/hash + 依赖扫描门禁。**
5. **SEC-29 + SEC-11 生产 `ENV=dev` 默认带入（中）**：会开启 net_guard allowlist 分支与 DEBUG 日志，叠加 SSRF/信息泄露面。**生产 compose 显式 `ENV=prod` + 启动断言 + CI 校验。**

---

## 九、本域结论

1. **认证与密钥底座合格**：Argon2id 默认参数、假哈希防枚举、AES-256-GCM 随机 nonce、日志敏感字段掩码、JWT+Redis 双重吊销均已实现且实现正确（`security.py`、`auth/service.py`、`deps.py`、`logging.py`）。可加固项是「密钥强度断言、吊销 TTL 与 token 有效期解耦、token 存储由 localStorage 改 HttpOnly Cookie」。
2. **SSRF 防护是当前工程质量最高的一块**：DNS 全结果 fail-closed 校验 + 连接绑定校验 IP + Host/SNI 保留 + `trust_env=False` + 禁止重定向，实际消除了 DNS rebinding TOCTOU；本地语义验证未发现 IPv6/非规范 IP 绕过。唯一残余是 `NET_GUARD_ALLOW_HOSTS` 依赖 `ENV!=prod` 这一配置开关。
3. **注入面总体收敛**：无原生 SQL 拼接、无 `eval/subprocess/pickle/yaml.load`、`safe_calculate` 白名单无绕过、Markdown 前端净化、RAG 与用户输入均有 XML 沙箱。上传面缺 MIME/magic bytes 与「先收后验」，属可加固缺口。
4. **限流与配额存在两处实质缺口**：登录限流的 IP 来源可伪造（待验证），聊天日配额存在并发 TOCTOU；此外费用放大无 token/成本上限。二者都可被正常登录用户或多账号利用，需在下一轮修复。
5. **性能与稳定性无压测证据**：连接池 20+20、SSE 长连接、HNSW 查询计划、25 路并发假设均**未验证**；代码层超时/取消/断开持久化/ARQ 幂等重试设计合理，未见资源泄漏与无界增长面。
6. **部署安全基本达标但有中风险配置项**：生产网络隔离、TLS、密钥必填、备份/恢复脚本齐备；缺口是镜像 root、依赖不锁定、备份明文、`ENV=dev` 默认值、无 CSP。
7. **阻断级结论：无。** 本轮未发现「已证实且可直接利用」的阻断级安全问题；最高风险 SEC-04 为「高（待验证）」，须以实际部署的 XFF 抓包结论决定是否升级为阻断。

> 证据边界声明：本报告所有「已证实」仅指「代码/配置行为已核实」；「理论可行」指「存在明确路径但未实际利用」；「待验证/未验证」指「无运行时/压测/联网证据」。未做任何主动攻击或外网探测，容量与漏洞结论不得作为生产通过依据。