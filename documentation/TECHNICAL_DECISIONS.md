# CampusMind 技术决策记录（TECHNICAL_DECISIONS.md）

本文档采用轻量级 **ADR（Architecture Decision Record）** 格式，记录 CampusMind MVP 阶段的关键技术选型、论证依据、备选方案对比及架构影响。

> **治理原则**：一经项目负责人确认批准，编码执行模型不得在开发过程中擅自更改本文档锁定的核心技术栈与存储模型。如遇特殊阻塞需变更，必须提交书面说明由首席软件架构师评审。

---

## ADR-001：采用“前后端分离 + 模块化单体后端”而非微服务架构

- **状态**：已采纳（待项目负责人确认）
- **背景**：项目长期愿景为多高校 AI Agent 生态平台，但首期交付窗口严格限定在 **14 天**内，团队需独立完成从 0 到公网部署及真实师生试用。
- **决策**：采用 **模块化单体后端（Modular Monolith） + 独立 SPA 前端**，辅以共享代码库的轻量异步 Worker 进程处理文档向量化。后端内部按业务领域（`auth`、`users`、`chat`、`knowledge`、`notices`、`guides`、`tickets`、`ai_gateway`、`quotas`、`audit`）严格分包，模块间通过明确的 Service 接口交互，禁止跨模块随意拼装私有逻辑。
- **备选方案对比**：
  - *微服务架构（网关 + 用户服务 + 知识库服务 + AI 服务 + 工单服务）*：部署运维复杂、分布式联调与容器内存开销成倍放大，14 天内必将拖垮交付进度，属于典型的过度设计。
  - *Next.js 前后端全栈耦合*：初期页面快，但重度 PDF/DOCX 中文解析与 RAG 数据管线在 Node.js 生态成熟度弱于 Python，后期拆分演进成本高。
- **架构影响**：单台 4C8G（甚至 2C4G）云服务器即可稳定承载全套生产环境；未来进入 P2 高并发阶段时，可将 `knowledge` 或 `ai_gateway` 模块低成本独立拆分为微服务。

---

## ADR-002：后端核心框架选用 Python 3.12 + FastAPI + SQLAlchemy 2.0 (Async)

- **状态**：已采纳
- **背景**：系统核心链路高度依赖多格式文档解析（PDF/DOCX/MD/TXT）、中文文本切分、Embedding 批处理、LLM 流式代理、Token 计算及未来 Agent 工具链扩展。
- **决策**：
  - 语言与框架：**Python 3.12** + **FastAPI**
  - ORM 与数据库迁移：**SQLAlchemy 2.0（异步模式 `asyncpg`）** + **Alembic**
  - 数据校验：**Pydantic v2**
- **选型理由**：
  1. **AI 原生生态最优**：Python 拥有最成熟的文档解析库（`PyMuPDF`、`python-docx`）、分词与 Token 统计库（`tiktoken`）及大模型 SDK，无需跨语言桥接。
  2. **高并发异步流式能力**：AI 对话存在长达数秒至十余秒的外部网络 I/O 等待，FastAPI 原生 `async/await` + `StreamingResponse (SSE)` 可在单进程内轻松维持数十路并发流式长连接而不阻塞常规 CRUD 请求。
  3. **契约自动化**：Pydantic v2 强类型 Schema 直接生成 OpenAPI 3.1 规范，大幅降低前后端编码模型的联调出错率。
- **备选方案对比**：
  - *Java (Spring Boot 3)*：企业级规范强，但在 14 天敏捷窗口内样板代码重，且文档清洗与 RAG 调优生态不如 Python 直接。
  - *Go (Gin)*：二进制部署轻巧，但复杂中文 PDF/Word 解析库匮乏，极易在知识库模块踩坑。

---

## ADR-003：数据库与向量存储一体化选用 PostgreSQL 16 + pgvector

- **状态**：已采纳
- **背景**：P0 要求同时支撑结构化业务数据（用户、权限、工单、通知、配额流水）与校园知识库向量相似度检索，且明确要求**“严格区分文档处理状态和业务有效状态，避免已经过期的政策继续被当作有效规定”**，同时预留多高校租户隔离能力。
- **决策**：统一采用 **PostgreSQL 16**（官方 `pgvector/pgvector:pg16` 镜像），在单数据库实例中同时存储关系表与 `knowledge_chunks` 向量表（建立 `HNSW` 余弦距离索引）。
- **选型理由**：
  1. **强一致的元数据过滤（核心优势）**：检索校园知识时，可通过单条 SQL 联表过滤 `tenant_id = :tid AND processing_status = 'READY' AND effective_status = 'ACTIVE'` 后再执行向量近邻搜索。当管理员下架过期政策时，**毫秒级实时生效**，彻底根除“关系库与独立向量库双写不一致导致 AI 引用过期校规”的严重隐患。
  2. **大幅降低运维与服务器成本**：省去独立部署 Milvus / Qdrant / Elasticsearch 所需的额外 4GB–8GB 内存及双备份脚本，单条 `pg_dump` 即可完整备份业务数据与向量索引！
  3. **性能充裕**：在单高校至十余所高校规模（10 万–100 万级文档切片）下，`pgvector` HNSW 索引检索延迟稳定在 **10ms–80ms**，远超 MVP 需求。
- **备选方案对比**：
  - *MySQL + ChromaDB*：Chroma 独立服务生产稳定性一般，跨库元数据过滤及事务删除繁琐，备份需维护两套机制。
  - *PostgreSQL + Milvus*：Milvus 资源占用极高，适合千万级以上向量规模（留作 P2 演进选项，通过 `VectorStoreRepository` 接口解耦）。
- **关键技术约束**：Embedding 向量维度在系统配置中统一标准化（默认 `1024` 维，主流模型如阿里 `text-embedding-v3`、智谱 `embedding-3`、`BAAI/bge-m3`、OpenAI `text-embedding-3-small(dimensions=1024)` 均原生支持）。**聊天生成模型允许跨供应商热切换，但更换不同向量空间的 Embedding 模型后必须触发知识库“一键全量重索引”**。

---

## ADR-004：缓存、防刷限流与异步文档解析选用 Redis 7 + ARQ

- **状态**：已采纳
- **背景**：
  1. 上传数十页 PDF《学生手册》进行解析、切片与批量 Embedding 调用通常耗时 10–45 秒，HTTP 同步接口处理必将超时且易因瞬时错误中断；
  2. P0 要求实现接口防异常高频调用、每日 AI 配额快速拦截及禁用账号即时生效。
- **决策**：引入 **Redis 7** 作为缓存与消息代理，搭配基于 Python `asyncio` 的轻量级任务队列 **ARQ** 运行独立 `worker` 进程处理知识库入库与重索引任务。
- **选型理由**：
  - 相比重型 `Celery + RabbitMQ`，`ARQ` 与 FastAPI 完全共享异步 SQLAlchemy 连接池与业务 Service 代码，零序列化心智负担，配置仅需数十行代码。
  - Redis 原子计数器（`INCR` + `EXPIRE`）完美支撑每分钟滑动窗口防刷限流（Rate Limiting）与已禁用用户 Token 黑名单秒级拦截。

---

## ADR-005：前端技术栈选用 React 18 + TypeScript + Vite + Tailwind CSS + shadcn/ui

- **状态**：已采纳
- **背景**：PRD 3.11 要求响应式 Web（PC/平板/手机三端良好适配）、浅色/深色/跟随系统主题无缝切换、简约现代科技风，且包含面向师生的综合工作台与面向管理员的多模块后台。
- **决策**：
  - 构建与底座：**React 18** + **TypeScript 5** + **Vite 6** + **React Router v6**
  - UI 与主题体系：**Tailwind CSS v3** + **shadcn/ui（基于 Radix UI 无障碍原语）** + **Lucide Icons**
  - 服务端状态与请求：**TanStack Query v5** + 原生 `fetch`（封装 `@microsoft/fetch-event-source` 或标准 `ReadableStream` 处理带鉴权 Header 的 SSE 流式对话）
  - 安全 Markdown 渲染：**react-markdown** + **remark-gfm** + **rehype-sanitize**
- **选型理由**：
  1. `shadcn/ui` + CSS Variables 原生提供无闪烁的 `Light / Dark / System` 三态主题切换与极简现代科技视觉风格。
  2. 响应式能力极强：同一套代码通过桌面端固定侧边栏（Sidebar）+ 移动端抽屉菜单（Sheet/Drawer）与自适应卡片网格，低成本高质量覆盖 PC、平板与手机端。
  3. 组件代码直接内置于仓库 `src/components/ui/`，编码模型完全可见可控，避免第三方黑盒组件库样式覆盖冲突。

---

## ADR-006：AI 模型网关采用“OpenAI 兼容协议统一适配 + 服务端加密密钥库 + 自动主备容灾”

- **状态**：已采纳
- **背景**：P0 要求管理员可在后台动态配置模型供应商、模型名、API Key 与参数，支持主模型与备用模型自动故障切换，记录失败与 Token 消耗，且严禁将 API Key 暴露给前端。
- **决策**：
  1. **不引入重型黑盒编排平台（如独立部署 Dify/FastGPT）**，也不强耦合复杂的 `LangChain` 多层抽象链，而是在后端 `app/modules/ai_gateway/` 基于官方 `openai` Async SDK 构建清晰的 **`LLMGateway` 服务层**（目前 DeepSeek、通义千问 DashScope、智谱 ZhipuAI、Moonshot、硅基流动、OneAPI、OpenAI 等均原生支持 OpenAI 兼容接口 `base_url + api_key + model`；若后续接入非兼容协议，仅需实现 `BaseLLMProvider` 接口）。
  2. **密钥落库加密**：管理员在后台提交的 `api_key` 使用服务端环境变量中的 `APP_MASTER_KEY`（32 字节密钥，基于 `cryptography` 库的 `AES-256-GCM`）加密后存入数据库 `ai_model_configs.encrypted_api_key`；查询接口永远只返回掩码字符串。
  3. **主备切换状态机（Failover Policy）**：
     - 发起对话时优先选取 `PRIMARY` 模型；
     - 当捕获到连接超时（首包 > 8s）、HTTP `429 Too Many Requests`、HTTP `5xx` 服务端错误或连接拒绝时，网关立即记录一条 `FAILED` 调用日志，并在同一次用户请求内**自动无缝切换至已启用的 `BACKUP` 模型**重试一次（标记 `is_fallback = true`）；
     - 若主备均失败，向前端返回结构化友好错误提示，不暴露底层堆栈与敏感地址。

---

## ADR-007：Hybrid AI 助手采用“轻量意图路由 + 受控 RAG + 可插拔 Skill 接口”替代重型自主 Agent

- **状态**：已采纳
- **背景**：PRD 要求统一 AI 入口自动识别问题类型（校园问题 / 通用问题 / 混合问题），优先依赖可信校园资料并拒绝编造校规，同时长期向多 Agent 生态演进。
- **决策**：MVP 阶段**不采用多轮 ReAct 循环推理 Agent**（延迟高达 15–40 秒、Token 消耗翻 3–5 倍且易陷入死循环），而是采用 **两阶段确定性路由管道（Deterministic Intent Router + Skill Handler）**：
  1. **阶段一（快速意图分类与查询改写）**：结合多轮对话最近上下文，通过极低延迟的轻量结构化分类调用（叠加高频校园关键词规则快速通道），在 < 800ms 内输出 JSON 路由决策：`intent` $\in$ `{CAMPUS_RAG, SERVICE_GUIDE, HYBRID, GENERAL, OUT_OF_SCOPE_PRIVATE}` 及改写后的独立检索词 `rewritten_query`（解决用户追问“那补办需要多少钱？”缺少主语导致向量检索失效的问题）。
  2. **阶段二（分派至标准 `AgentSkill` 处理器）**：
     - 定义统一的抽象基类 `BaseAgentSkill(name, description, can_handle, execute_stream)`；
     - MVP 内置三个核心 Skill：`CampusKnowledgeSkill`（强约束校园知识问答，附引用溯源与无依据拒答）、`HybridAssistantSkill`（结合检索到的校园背景与通用模型建议）、`GeneralChatSkill`（通用学习与教学问答）；
     - 若识别为用户询问“查我上学期高数挂没挂科”等校内个人隐私数据（`OUT_OF_SCOPE_PRIVATE`），直接走确定性安全提示：说明平台暂未对接教务个人成绩系统，并引导查阅对应教务办事指南。
- **架构优势**：首字延迟快、成本低、校规防幻觉高度可控，同时 `BaseAgentSkill` 注册表结构直接为 P2 阶段的动态 Agent 注册中心预留了标准插槽。

---

## ADR-008：预埋轻量级单库逻辑多租户（`tenant_id`）支撑多高校演进

- **状态**：已采纳
- **背景**：首期服务云南财经大学，长期扩展至多所高校，PRD 5.4 要求避免硬编码学校名称与数据，但不要提前建设复杂多租户 SaaS。
- **决策**：
  1. 建立 `tenants` 基础表，系统初始化时自动写入默认租户记录（`code = 'ynufe'`, `name = '云南财经大学'`，以及可配置的平台副标题、欢迎语、服务请求免责声明文案）。
  2. 所有核心业务实体表（用户、知识分类、文档、向量切片、通知、FAQ、办事指南、服务请求、模型配置、额度策略）均包含 `tenant_id UUID NOT NULL` 字段并建立复合索引。
  3. 后端通过统一依赖注入 `get_current_tenant()` 解析当前租户（MVP 默认取环境变量 `DEFAULT_TENANT_CODE=ynufe`，未来仅需改为从子域名或用户令牌解析即可升级为完整多校 SaaS），前端通过公开配置接口动态渲染学校名称与品牌文案，全代码库**零硬编码“云南财经大学”**。

---

## ADR-009：容器化交付与未备案域名“两阶段公网部署”策略

- **状态**：已采纳（基于目标域名尚未完成 ICP 备案现状锁定）
- **背景**：第一版必须在 14 天内通过公网域名 + HTTPS 访问完成真实师生验收，但当前目标公网域名**尚未完成中国大陆 ICP 备案**（大陆节点云厂商网关会强制阻断未备案域名的 `80/443` 端口）。
- **决策**：
  1. **容器编排**：统一使用 `docker-compose.prod.yml` 编排 `caddy`（自动申请 Let's Encrypt SSL 证书、静态托管、SSE 无缓冲反代）、`api`、`worker`、`postgres`、`redis` 与定时备份脚本。
  2. **第一阶段（第 14 天 MVP 上线节点）**：部署于 **中国香港（推荐首选：阿里云/腾讯云香港地域，距云南直连延迟约 40–60ms）或新加坡云服务器**。该节点合法免除大陆管局 ICP 前置拦截，域名解析后当日即可启用全站 HTTPS，且访问国内 DeepSeek 与阿里云百炼 API 均畅通。
  3. **第二阶段（备案完成后平滑迁回）**：第 1–2 天并行提交国内 ICP 备案；待备案号下发后，通过 `backup.sh` 导出全量数据库与上传文件并在国内服务器执行 `restore.sh` + 切换 DNS 解析，15 分钟内零代码改动迁回国内。
- **备选方案**：*仅用公网 IP + HTTP 裸跑国内节点* —— 违背 PRD 第六章与 7.2 节“域名访问 + 生产环境 HTTPS”安全硬指标，浏览器会标记“不安全”且密码/Token 面临传输窃听风险，予以否决。

---

## ADR-010：首批模型组合锁定及 DeepSeek 无官方 Embedding 模型的替代决策

- **状态**：待项目负责人确认（Embedding 替代项）
- **背景**：项目负责人指定首批主对话模型为 **DeepSeek**、备用对话模型为 **阿里云百炼通义千问**，并原计划使用 DeepSeek 作为 Embedding 模型。经技术核查，**DeepSeek 官方 API（`https://api.deepseek.com`）目前仅提供对话与推理模型（`deepseek-chat` / `deepseek-reasoner`），并未提供任何 Embedding 向量模型及 `/v1/embeddings` 接口**。
- **决策与方案对比**：
  - **对话模型组合（已锁定）**：
    - `PRIMARY`（主模型）：**DeepSeek**（`base_url: https://api.deepseek.com/v1`, `model: deepseek-chat`）
    - `BACKUP`（备用模型）：**阿里云百炼通义千问**（`base_url: https://dashscope.aliyuncs.com/compatible-mode/v1`, `model: qwen-plus`）
  - **Embedding 向量模型替代方案评估**：
    - **方案 A（强烈推荐）：直接复用已有的【阿里云百炼】账号与 API Key，选用 `text-embedding-v3`（或 `text-embedding-v4`）**
      - *优点*：无需额外注册第三个供应商或再次充值，直接使用备用模型的同一套百炼 API Key 与 `https://dashscope.aliyuncs.com/compatible-mode/v1` 地址；原生支持 `dimensions=1024`，中文政策制度检索精度极高，单价极低（约 0.0005 元/千 Token）。
      - *技术约束*：百炼兼容接口强制要求单次请求文本数组长度 **`batch_size <= 10`**，后端切片向量化批大小统一锁定为 `10`。
    - **方案 B（备选）：接入硅基流动（SiliconFlow）调用开源 `BAAI/bge-m3`（1024 维）**
      - *优缺点*：同样兼容 OpenAI 协议且为 1024 维，但需额外注册维护第三个平台账号与账单。
    - **方案 C（不推荐）：在应用容器内本地运行 CPU 版 `bge-base-zh` 模型**
      - *否决原因*：需打包 PyTorch/ONNX 依赖使镜像膨胀至 3GB+，且在 2C4G/4C8G 云服务器上解析长文档会打满 CPU 阻塞正常 Web 请求。
- **架构影响**：数据库维持 `VECTOR(1024)` 不变，网关 Embedding 调用强制执行 `batch_size = 10` 分批发送并显式传递 `dimensions=1024, encoding_format="float"`。
