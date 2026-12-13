# CampusMind 第二轮独立 AI 交叉审计报告

- **报告编号**：CROSS-AUDIT-R2-07（汇总与裁决）
- **报告角色**：第二轮独立 AI 交叉审计团队 · 汇总与裁决审计员（T7）
- **报告日期**：2026-12-12
- **代码基线**：`HEAD=328a77f8d6b5de29ec6b8a1a39a77b344b589d07`
- **输入证据**：`evidence/12-cross-audit/01-runtime-evidence.md` ~ `06-security-performance.md`（T1~T6）
- **第一轮结论源**：`docs/v1.1-planning/PROJECT_AUDIT.md`、`CURRENT_AGENT_ANALYSIS.md`、`DATABASE_AUDIT.md`、`docs/v1.1-planning/review/V1.1_INDEPENDENT_REVIEW_DIFF.md`、`evidence/11-project-audit/01~05`
- **交付性质**：面向项目负责人的正式审计交付物（只读审计，未修改任何源码/配置/数据库业务数据）

---

## 0. 摘要与总体结论

本轮以 `328a77f`（相对上一轮 `a990364` 仅多出 5 份审计文档提交，业务代码等同）为唯一基线，独立复核 6 份领域审计并抽查源码与历史运行证据，确认 CampusMind 已从第一轮描述的“混合意图分类器 + 固定 RAG 管道 + 提示词模板路由”实质性升级为**可运行的真实受控多 Agent 执行器**：LLM 原生 Function Calling、身份强绑定的 ToolRuntime、写→确认→执行→写后验证的真实事务闭环、SSE 双帧协议、个人任务状态机均有代码级实现与强断言测试。但本轮同时确认，项目对外承诺的三项“核心可信能力”只兑现了一半：**答案正文引用编号与下发引用不一致（历史评测 15/32 题越界）**、**拒答文本仍展示引用卡片（至少 5 题）**、**真实业务写入被默认标记为模拟数据并可被演示重置整批删除**；叠加**真实注册用户无档案导致教务/班级通知链路为空**、**仅 6 Agent 种子时旧路由键静默降级 general**、**登录限流 IP 可被 XFF 伪造（高/待验证）**与**配额 TOCTOU/费用放大**。量化上：后端容器内全量 pytest 实测 **261 passed / 0 failed / exit 0（284.26s）**，前端 `npm run build`（tsc && vite build）实测 **exit 0 / tsc 0 错误 / 2035 modules / 6.99s**，健康检查 `{"status":"healthy","db":"up","redis":"up"}`，Alembic `0005`，知识库 36 篇全 READY/ACTIVE、713 chunks。**综合裁决：不建议当前代码直接进入面向真实师生的云端生产部署；可以有条件进入“受控预发布/封闭演示环境”。** 必须先闭环第四章的阻断项（RAG-01、BIZ-01、BIZ-02、AGT-02）与高风险项（SEC-04、RAG-02、FE-01、AGT-01），并在真实模型预算授权下复跑 32 题评测与基础压测、补齐真实 HTTPS 与浏览器实测，方可重新出具“可生产部署”结论。

---

## 一、审计范围、基线与方法

### 1.1 角色独立性与只读声明

- 本轮为**独立 AI 交叉审计**，非项目开发方自评；审计者不参与业务代码编写、不修改任何源码/配置/迁移/数据，仅写入本报告及同目录 01~06 证据文件。
- 只读纪律：未执行任何写库 SQL（仅 `SELECT`/`information_schema`）；未修改 `.env`；未新增迁移；未调用真实外部模型产生费用；未发起主动攻击/外网探测。
- 审计期间冻结版本：取证前后 `git rev-parse HEAD` 均为 `328a77f`；`git status --short` 仅出现 `?? evidence/12-cross-audit/`（审计产物目录，未跟踪），**业务代码与配置零改动**。

### 1.2 基线与历史口径

| 项 | 值 | 性质 |
|---|---|---|
| 本轮实测 HEAD | `328a77f`（`docs(audit): 第一阶段项目现状盘点基线（5 份文档）`） | 【运行证据】 |
| 上一轮修复基线 | `a990364`（`fix(v1.1): … 261 passed`），为 `328a77f` 的父提交 | 【运行证据】`git log` |
| 第一轮代码基线 | `a0bed5e`（业务代码冻结 `4dab9b5`） | 【历史】PROJECT_AUDIT |
| 第一轮阶段盘点基线 | `8360b6b` / `8360b6b`（11-project-audit） | 【历史】 |
| 差异判定 | `328a77f` 仅追加 5 份 docs，`backend/`、`frontend/`、`scripts/` 内容与 `a990364` 一致 | 【运行证据】git log + 工作区无差异 |

> **关键历史口径提示**：第一轮文档内部存在两套测试数字——`PROJECT_AUDIT.md` L100 记录 `137 passed / 128 def test_*`（基线 `a0bed5e`），而 `evidence/11-project-audit/01` 与 `a990364` 提交说明记录 `261 passed`。**本轮实测为 261 passed，137/128 属更早历史基线，不能用于当前版本**（详见第三章 A-01/A-02）。

### 1.3 证据分级定义（全文统一）

| 标记 | 含义 |
|---|---|
| **【代码证据】** | 本轮直接阅读当前源码/配置/迁移得到，附 `文件:行号`，可被任何人复核 |
| **【运行证据】** | 本轮在容器/数据库/构建链实际执行得到（pytest、npm build、health、只读 SQL、dry-run） |
| **【运行证据（历史）】** | 仓库内既有评测/测试产物，注明生成时点与基线，**不代表本轮实测** |
| **【推测】** | 无直接运行支撑的静态推断，明确标注，不作为结论依据 |

**历史证据与本轮实测严格区分**：凡引用 `evidence/08-testing-reports/*`、`evidence/11-project-audit/*` 的数字，一律标注为【运行证据（历史）】；本轮未运行的项目（32 题真实评测、真实模型端到端、浏览器 E2E、压测、HTTPS）一律写“未验证/阻塞”，**不以历史数字冒充本轮通过**。

### 1.4 审计方法与质量控制

1. 完整通读 T1~T6 六份领域报告（运行证据、RAG/知识库、Agent/工具、业务/隔离、前后端一致性、安全/性能）。
2. 对影响最终裁决的关键断言**独立抽查源码**：`admin_agents_router.py`（/test 伪探测）、`skills/__init__.py`（build_skill 与键空间）、`orchestrator.py`（prior_outputs）、`personal_tools.py`（真实写入 is_mock_data）、`chat/models.py`（messages 无 tenant_id）、`adminKnowledge.ts` vs `knowledge/schemas.py`（chunk_previews 错名）、`deps.py`（XFF 信任）、`quotas/service.py`（配额 TOCTOU）。
3. 对核心运行数字独立复算：历史 32 题 JSON 的 `ok` 分布与【资料N】编号越界（见 §3.3）。
4. 跨报告矛盾采用“**更精确、有行号或运行证据者优先**”原则裁决，并单列 §1.5。

### 1.5 跨报告矛盾与裁决（重要，避免以讹传讹）

| # | 矛盾点 | 各方说法 | 裁决与本报告采用值 | 依据 |
|---|---|---|---|---|
| C-01 | 审计基线 | T3/T4 正文写 `a990364`；T1/T5 实测 `328a77f` | **采用 `328a77f`**；代码等同，不影响结论 | T1 git 实测、T5 git log |
| C-02 | 自定义 Agent 是否可执行；duty_prompt 等是否零生效 | T4 §二仍沿用第一轮“硬编码、运行期零消费”；T3 证明 `build_skill` 已接入、duty_prompt/tool_whitelist/model_type 运行期生效 | **采信 T3**（有 `skills/__init__.py:164-209`、`registry.py:135-138`、`configurable.py:173-176,346-366` 行号，且本轮抽查 `build_skill` 确实存在） | 【代码证据】本轮 grep |
| C-03 | 32 题“3 专项通过” | PROJECT_AUDIT/05 写“3 专项通过、有效 32/32”；T1 指出 JSON `ok=None` | **采信 JSON 字段语义：29 自动通过、0 失败、3 待人工判定**；“3 专项通过”缺证据支撑 | 【运行证据（历史）】JSON + 脚本判定口径 |
| C-04 | 拒答仍展示引用题数 | T2 列 5 题（Q12/Q13/Q22/Q23/Q27）；本轮粗筛命中 7 题（另含 Q04/Q28） | **采用 T2 的 5 题**（人工判定更精确）；Q04/Q28 标“需人工复核” | 历史 JSON 复算 + T2 人工判定 |
| C-05 | 04 盘点“709+ 切片” vs 当前 713 | 历史 709+；本轮 713 | **当前 713 chunks**；709+ 为历史 | T1 只读 SQL |
| C-06 | `max_input_chars` 是否接入 | PROJECT_AUDIT #7 称未调用；T6 证明已接入 | **现状已修复（T6 正确）**；第一轮该结论已过时 | `chat/router.py:138-142`、`quotas/service.py:106-113` |
| C-07 | 管理端页面数 | PROJECT_AUDIT 8 页；T5 实测 10 页（含 ai-usage/demo-reset） | **现状 10 页**；第一轮 8 页已过时 | `App.tsx:168-169`、`AdminLayout.tsx:33-34` |
| C-08 | 会话/消息租户与角色 | T4 仍引第一轮“自定义 Agent 不可执行” | 采信 T3/T5 与源码；T4 该句为历史引用未更新 | 同上 C-02 |

---

## 二、独立审计报告（按领域归纳）

> 每节给出“关键结论 + 最重要问题”。严重度口径：**阻断=P0 级（阻断可信交付/可造成数据损失）**；**高=P1**；**中=P2**；**低=P3**。

### 2.1 RAG 与知识库（T2）

**关键结论**：入库、解析、切片、Embedding、向量落库、检索主链路**真实且完整**（36 文档 READY、713 chunks、HNSW 索引存在、强过滤 tenant+READY+ACTIVE+expiry、分类优先 + 0.58 强门 + 全库归并、无依据指令注入、untrusted docs 沙箱均真实）；**跨文档综合为“部分实现（50~60%）”**，引用生成真实但“引用与答案一致”不成立。本域真实实现度约 **62%**。

最重要问题：

1. **【阻断】RAG-01 答案正文【资料N】无任何后校验**：全仓无“解析正文编号并与 citations 范围校验”的逻辑（【代码证据】`skills/base.py:48-67`、`skills/campus_rag.py:73-82`）。历史评测 JSON 显示 **15/32 题**正文最大编号 > 本次 `citation_count`（本轮独立复算确认：Q01 cite=2→【资料4】、Q02 1→2、Q05 1→5、Q06 1→4、Q08 1→4、Q11 1→6、Q12 1→3、Q13 2→6、Q17 1→5、Q18 1→5、Q19 1→4、Q23 3→4、Q24 2→6、Q25 1→6、Q31 1→4）。后果：前端只能渲染 1~2 张卡片，用户看到【资料4】却无处可点，“编号与文档 1:1”在生成侧成立、在答案侧不成立。
2. **【高】RAG-02 拒答仍展示引用**：Q12/Q13/Q22/Q23/Q27 回答含“未检索到”语义但 `citation_count>0`（【运行证据（历史）】同 JSON）；根因 `RETRIEVAL_MIN_SCORE=0.45` 为弱噪声留通道、`build_citations` 不做相关性/拒答复核（`core/config.py:36`、`skills/base.py:48-67`）。
3. **【中高】RAG-03 `tool_results` 未沙箱进入 system**：`configurable.py:206-207`、`campus_rag.py:51-52`、`service.py:48-49` 直接拼接，仅 `json.dumps` 截断，未 escape/未包 `<untrusted_*>`；来源为知识库/通知/FAQ 文本（`tools/public_tools.py:155-165`）→ 提示注入面真实存在。
4. **【中】RAG-04 无文档级配额、无 Map-Reduce、无多轮检索**：仅 `chunk_id` 去重（`orchestrator.py:1069-1090`），单篇长 PDF 可占满 6/8 席位 → “跨文档综合”不可控；`_master_merge` 合并的是子 Agent 答案而非文档级摘要（`orchestrator.py:831-858`）。
5. **【中】RAG-07 按页独立切片**：跨页条款被硬切断、页间无重叠、短页碎片（`knowledge/chunker.py:86-97`）；PDF 表格/多栏丢失（`parsers.py:54`）、扫描件无 OCR（仅拦截）。
6. **【中】RAG-05 公共检索未设 `hnsw.ef_search`**：个人域显式 `SET LOCAL hnsw.ef_search=100`（`personal/retriever.py:43-50,101`），公共 `knowledge/retriever.py:38-96` 与 `orchestrator.py:1092-1142` 均无 → 使用 PG 默认 40，长尾条款召回偏弱（【推测】需 EXPLAIN 验证）。
7. **【中】RAG-08 引用只能定位到文档级**：`Citation` 无 `chunk_id/page_number`（`types/index.ts:55-66`、`base.py:54-62`），个人文档 `source_url=None` → 个人知识库答案不可回溯页码。

### 2.2 Agent 与工具执行（T3）

**关键结论**：Agent 能力已从“关键词脚本 + 单次 LLM 调用”升级为**可运行的真实受控多 Agent 执行器**：tools/tool_choice 透传、非流式与流式 tool_calls 解析、最多 4 轮工具循环、`MAX_TOOL_CALLS=3`、身份只从 `ctx.user` 读取（丢弃 LLM 入参的身份键）、工具级 role 授权、写→确认→执行→写后验证的真实事务闭环、六 Agent 注册驱动装配、SSE 双帧（tool_call start/end）、个人任务状态机均真实，并有 8 个以上强断言测试（真实 DB/事务/并行）。本域真实实现度约 **70%**。

最重要问题：

1. **【高（条件性）】AGT-02 键空间双轨导致静默降级**：`derive_plan` 对 SERVICE_GUIDE/ACADEMIC/CAMPUS_LIFE 仍输出 V1.0 旧键（`intent_router.py:315-331`），若租户注册表只含 6 个 V1.1 Agent（`seed_v11_demo` 只 upsert 6 行，`seed_agents.py:15-127`），旧键被过滤 → items 空 → `resolve_plan` **静默降级 general（无检索、无依据拒答）**，ACADEMIC/CAMPUS_LIFE/SERVICE_GUIDE/HYBRID 主链路失效（`orchestrator.py:287-295,332-334`）。需运行验证具体种子形态。
2. **【中高】AGT-01 SEQUENTIAL 前序输出接力只对新 Skill 生效**：编排层已累积 `prior_outputs`（`orchestrator.py:548-565`），但**仅 `ConfigurableToolSkill` 消费**（`configurable.py:218-223`，本轮抽查确认）；`academic.py:39-40`、`service.py:48-49` 只读 `tool_results`，不读 `prior_outputs`（本轮 grep 确认）→ 高频办事指南串行前序仍被丢弃。`tests/test_v11_agents.py:235-274` 用探针 Skill，存在代表性偏差。
3. **【中】AGT-03 `/agents/{id}/test` 仍为伪探测（第一轮指出、本轮未修复）**：本轮抽查 `admin_agents_router.py:285-311`，仍只判断 `agent.enabled` 并回填本地 `perf_counter`，不验证模型可达/工具白名单合法；`tests/test_agents_admin.py:281-302` 只断言响应三字段 → “假成功”长期绿。
4. **【中】AGT-04 额度按 `CHAT` 行数放大**：工具循环每轮与 Master 汇总均记 `usage_type=CHAT`（`configurable.py:243-260`、`orchestrator.py:808-812`），而 `_used_today` 统计所有 `CHAT+SUCCESS`（`quotas/service.py:117-129`）→ 单条消息最多消耗 4~5 次额度，与“每问 1 次”口径不符。
5. **【中】AGT-05 `agent_registry.allowed_roles` 运行期零使用**：DTO 有字段、seed 有值，但 `ConfigurableToolSkill` 不接收、管理端 schema 无该字段（`registry.py:39,56`、`admin_schemas.py:12-23`、`runtime.py:386`）→ 角色授权只在工具级，不在 Agent 级；学生可被路由到 `teacher_agent`（最终被工具层 403 拦截）。
6. **【中】AGT-06 隐私拦截两条软旁路**：短多轮含“它/这个/该/那/上面”时跳过整个 `quick_route`（`intent_router.py:152-164,355`），PRIVATE 正则不执行；`scene_route` 先于 PRIVATE（`:346-348,182-192`）。规则命中路径已闭环（`resolve_plan:220-228` + 确定性 Skill），但旁路仅靠 LLM。
7. **【中低】AGT-09 中断恢复语义不完整**：`reap_stale_personal_tasks` 把超时 running 直接置 failed，不写 `needs_reconciliation`、不写执行记录（`task_service.py:788-829`）；若进程在“业务行已提交、任务未 completed”窗口崩溃，会留下业务行 + failed 任务且无可对账信号。

### 2.3 业务完整性与隔离（T4）

**关键结论**：RBAC 与个人数据隔离**实现质量高**（`require_roles` 全端点覆盖 65 处 + 路由器级依赖；个人域 `user_id+owner_id+tenant_id` 三重过滤、404/403 语义与 G-06 一致；末位管理员行锁保护；禁用/改角色/改密即时吊销 JWT，均有代码与测试）。但**业务可用性实质是“8 个演示账号上的模拟闭环”**：学生端代码级约 75%、教师端约 70%，而真实账号可用度仅约 **20%**。

最重要问题：

1. **【阻断】BIZ-01 真实业务写入默认 `is_mock_data=true`，可被 demo reset 整批删除**：全部模拟业务模型默认 `default=True, server_default='true'`（`campus_sim/models.py:59,105,146,174,214,253,296,345,406,484`）；真实写入路径（报修 `personal_tools.py:1458-1476`、班级通知 `:1326-1340`、奖学金申请 `:1539-1556`）**均未传 `is_mock_data`**（本轮抽查确认）；`_purge_demo` 按 `model.is_mock_data IS TRUE` 删除（`seed_data.py:456-499`）→ **一次管理员 `POST /admin/demo-env/reset` 会删除真实报修/通知/申请等业务行**；且前端一律以“模拟数据”展示真实业务。权限本身正确（ADMIN 守卫），但数据边界错误。
2. **【阻断】BIZ-02 无任何建档链路**：注册（`auth/service.py:61-79`）与管理员建号（`users/service.py:147-158`）都不创建 `personal_profiles`；全仓无 `PersonalProfile(` 新建点，仅 `seed_v11_demo` 建档（`seed_data.py:645-700`）。【运行证据】真实注册学生账号（邮箱脱敏）**无档案行** → GET `/personal/profile` 恒 404（`profile_service.py:92-93`），课表/成绩/考试/班级通知全部落空。新用户可登录，但个人业务不可用。
3. **【中高】BIZ-03 学生报修/奖学金“只写不读”，教师作业管理缺端点**：API 设计要求 `GET /student/repair-orders`、`GET /student/applications`、`POST /student/scholarship-check`、`GET /teacher/assignments`、`GET /teacher/assignments/{id}/status`、后台 `GET/PATCH /admin/repair-orders`（`V1.1_API_DESIGN.md:259-261,265-268,318`），现状 `student_router.py` 仅 6 端点、`teacher_router.py` 无作业列表；`BusinessRepairOrder` 除写入/种子外无读取查询（`personal_tools.py:1431-1495`）→ 学生提交后无进度、教师无法查作业/未交名单（仅能通过对话工具）。
4. **【中】BIZ-04 `messages` 无 `tenant_id`（第一轮已列，仍未解决）**：`chat/models.py:39-65` 仅 `conversation_id`；会话读取依赖上一层 `conversation.user_id`（`chat/service.py:97-104`），且 `get_owned_conversation` 只比 `user_id`、不比 `tenant_id`。当前单租户不可利用，但属结构性隔离弱点，离线导出/BI/新代码分页可跨租户。
5. **【中】BIZ-05 租户来源固定为默认租户**：`deps.py:60-70` 固定 `DEFAULT_TENANT_CODE`；tickets/chat 建会话使用默认租户（`tickets/router.py:35,59,110,132`、`chat/router.py:68`）；`reap_stale_personal_tasks` 对账 UPDATE 无 `tenant_id`（`task_service.py:804-816`）→ 多租户下 ADMIN 可回收/改写他租户 running 任务。
6. **【中】BIZ-06 Redis 业务序列键无租户前缀**：`service_request_seq:{date}`（`tickets/service.py:27,201-205`）、`v11:repair_order_no:{date}`（`personal_tools.py:1421-1427`）全租户共享 → 多租户下号段漂移/业务量泄露。
7. **【中】BIZ-07 demo reset 与对账不写审计**：`personal/demo_router.py:59-64` 仅 `logger.info`；`personal/admin_router.py:75-88` 对账无审计；运行库 `audit_logs` 无 `DEMO_RESET` 动作。【运行证据】

### 2.4 前后端一致性（T5）

**关键结论**：不存在“前端假调用/假页面”：前端 **110 个唯一 method+path 调用 100% 命中真实后端路由**，25 页中 **24 页有真实读写链路**、0 纯静态页；后端约 120 端点逐一映射。响应字段严格一致 **101/110（91.8%）**，页面功能真实性 **24/25（96%）**。本域实现度约 **85%**。

最重要问题：

1. **【高】FE-01 管理端知识库详情切片预览永远为空**：前端类型读 `docDetail.chunks` 与 `token_count`（`frontend/src/api/adminKnowledge.ts:59,64`），后端字段为 `chunk_previews` 且无 `token_count`（`knowledge/schemas.py:78`）；页面 `AdminKnowledgePage.tsx:999-1004` 读取 `chunks` → 切片预览永不显示、“共 N 个”永不出现。因 TS 类型里 `chunks` 仅存在于前端类型，`tsc` 不会报错（T5 静态研判、T1 实测 build 0 错误共同印证），属隐性展示失效。
2. **【中】FE-02 个人日程页把演示课程当真实课表展示且无标注**：`CourseBlockOut` 无 `is_mock_data`（`schedule_service.py:110-121,329-351`），UI 标题“本学期课程安排”（`PersonalSchedulePage.tsx:382`）→ 演示账号被理解为真实课表。
3. **【中】FE-03 任务创建/编辑/手动完成无前端入口**：`createTask` 已封装但无页面调用，`PATCH /personal/tasks/{id}` 前端连 API 函数都无（`api/personal.ts:122-132,385-391`），页面只 list/get/confirm/cancel。
4. **【中低】FE-04 / FE-05 “后端有能力、前端无入口”**：管理端个人档案维护与任务对账无页面入口（`api/adminPersonal.ts:26-42`）；学生/教师 4 个薄转发确认端点无 UI（学习计划确认、报修转发、班级通知发布、作业提醒，`api/student.ts:95-116`、`api/teacher.ts:61-86`），实际动作只能走聊天确认卡。
5. **【低】FE-15 `tool_call` 合并键仅为 `tool_name`**：同一轮同名工具并行/重入时 `end` 覆盖前一条 `start`（`useSSEChat.ts:121-135`）；第一轮记录“tool_call 合并显示已修复”，本轮细化发现同名工具场景仍会少显示。
6. **【低】FE-07 通知创建时勾选“置顶”被静默丢弃**：`NoticeCreate` 无 `is_pinned`，前端表单有开关（`AdminNoticesPage.tsx:122-137`、`notices/schemas.py:10-15`）。

### 2.5 安全、性能与稳定性（T6）

**关键结论**：**未发现“已证实且可直接利用”的阻断级安全问题**；认证底座（Argon2id 默认参数、假哈希防枚举、AES-256-GCM、日志掩码、JWT+Redis 双重吊销）与 SSRF 防护（DNS 全结果 fail-closed + 连接绑定校验 IP + Host/SNI 保留 + `trust_env=False` + 禁止重定向，消除 DNS rebinding TOCTOU）、SQL 参数化、`safe_calculate` AST 白名单、Markdown 前端净化均**核实有效**。风险集中在“防护有效性依赖部署/配置假设”和“并发配额/费用放大”。本域实现度约 **75%**。

最重要问题：

1. **【高（待验证）】SEC-04 登录/注册限流按可伪造的 XFF 首跳**：`get_client_ip` 取 `X-Forwarded-For` 首跳（`common/deps.py:28-38`，本轮抽查确认），无信任代理白名单；`deploy/Caddyfile` 未显式覆盖该头。若反代保留客户端自带 XFF，攻击者每次伪造不同首跳即可让 `rl:auth:login:{ip}` 每请求新 key → **“10 次/分防爆破”形同虚设**；同时无账号级失败计数/锁定。需部署抓包验证。
2. **【中】SEC-05 聊天日配额 TOCTOU**：`enforce_daily_quota` 先 `count` 再放行（`quotas/service.py:55-64`，本轮抽查确认），用量流水在生成结束后才提交 → 30~45s 生成窗口内同一用户并发 N 请求可全部通过预检，当日次数可超发。
3. **【中】SEC-07 单次对话放大 4~6 次计费调用，无 token/成本上限**：一次提问可能触发意图分类 + Embedding + 1~2 子 Agent + Master + 标题（`chat/service.py:340-342,383-393,421-427`、`orchestrator.py:538-669,792-829`），而配额只计 `CHAT` 次数 → 已登录用户可放大上游成本。
4. **【中】SEC-01 + SEC-03 JWT 强度与吊销 TTL 耦合**：启动只校验 `JWT_SECRET` 非空、不校验长度/熵（`core/config.py:58-72`）；`user_revoked` TTL 固定 24h（`users/service.py:30`），若 token 有效期调 >24h，禁用/降权后旧 token 可能在吊销标记失效后继续有效。
5. **【中】SEC-09 上传仅扩展名校验，无 MIME/magic bytes**：伪扩展名文件被写入磁盘并交 worker 解析（`knowledge/service.py:221-223`、`knowledge/tasks.py:89-97`）→ 依赖 PyMuPDF/python-docx 解析漏洞；建议非 root/无网 worker 解析。
6. **【中】SEC-11 + SEC-29 生产 `ENV=dev` 默认值**：`.env.example` 默认 `ENV=dev`、当前 `.env` 实测 `ENV=dev`；若生产忘记改，`net_guard` allowlist 在非 prod 生效、日志降 DEBUG，叠加 SSRF/信息泄露面。
7. **【中】SEC-14 + SEC-30 构建不可复现**：后端镜像 root 运行、基础镜像未固定 digest、`pyproject.toml` 依赖全 `>=` 无 lock/hash（`Dockerfile:1-25`、`pyproject.toml:10-30`）；未联网做 CVE 扫描。
8. **【中】SEC-15 备份明文落盘**：`pg_dump -Fc` + uploads tar 落仓库根 `backups/`，无加密、未显式 `chmod 600`（`deploy/scripts/backup.sh:7,16,30-44`）→ 含 PII/全文。
9. **【未验证】性能**：连接池 `20+20`、SSE 长连接、HNSW 查询计划、25 路并发假设均无压测证据；代码层超时/取消/断开持久化/ARQ 幂等重试设计合理，未见资源泄漏与无界增长面。

---

## 三、第一轮审计结论验证表

> **判定口径（任务统一）**：A=第一轮断言正确且本轮已验证（若现状已修复/已过时，标注“现状变化”）；B=第一轮已指出但本轮发现仍未解决（部分或全部）；C=第一轮遗漏（本轮新增）；D=第一轮判断不准确/夸大/过时；E=必须真实运行才能确认（本轮未跑即不得视为通过）。
> 子报告原始分类（A/B/C/D/E）与之不完全同义：T2 的 B=夸大、C=漏报、D=不完整；T4 的 A/B/C/D/E=代码/运行/契约/加固/测试。本表已统一映射。

### 3.1 PROJECT_AUDIT / 05 基线（测试、构建、评测、部署）

| # | 第一轮断言（出处） | 本轮独立核验结果 | 判定 | 证据 |
|---|---|---|---|---|
| A-01 | 后端 `137 passed / 0 failed`、退出码 0（PROJECT_AUDIT L100；REVIEW L15-19，基线 a0bed5e/4dab9b5） | 【运行证据】当前 HEAD 实测 **261 passed / 0 failed / exit 0（284.26s）** | **A（历史基线成立，现状已变）** | T1 pytest 原始输出 |
| A-02 | “11 个测试文件、128 个 `def test_*`、参数化共 137 用例”（PROJECT_AUDIT L69；REVIEW L17） | 【运行证据】当前 27 个 `test_*.py`、234 个 `def test_*`、收集 261 用例 | **A（对 a0bed5e 成立）/ D（对当前口径过时）**；第一轮文档内部另有 261 口径，需统一 | T1 静态口径 + 实测 |
| A-03 | 前端 `npm run build` 未复跑（PROJECT_AUDIT L102；REVIEW L21） | 【运行证据】本轮复跑 `npm run build`（tsc && vite build）：exit 0、tsc 0 错误、2035 modules、6.99s | **A（第一轮“未验证”标注正确；本轮已补为通过）** | T1 构建原始输出 |
| A-04 | 32 题：29 自动通过 / 0 失败 / 3 专项通过，有效 32/32（PROJECT_AUDIT L101；05 文档 L48） | 【运行证据（历史）】JSON `generated_at=2026-12-10`：passed=29、failed=0、`ok=None` 3（Q24/Q31/Q32）；**本轮未复跑** | **D（“3 专项通过”口径不准确，应为待人工判定）+ E（本轮未运行）** | JSON 字段 + `eval_32_questions.py` 判定口径 |
| A-05 | 37 表迁移 head（05 文档 L48） | 【运行证据】`\dt` 38 行 = 37 业务表 + `alembic_version`；version_num=0005 | **A** | T1 只读 SQL |
| A-06 | 36 文档全 READY（05 文档 L48） | 【运行证据】36 全部 READY/ACTIVE；713 chunks | **A（切片数由历史 709+ 更新为 713）** | T1 只读 SQL |
| A-07 | “无 P0/P1 阻断”（05 文档 L48，依据 261 passed/0 failed） | 本轮静态+运行复核发现 RAG-01/BIZ-01/BIZ-02 三项阻断、SEC-04 等多项高风险；测试通过不等价于无阻断 | **D（第一轮推断超出测试证据，判断不准确）** | 第四章、T2/T4/T6 |
| A-08 | 注册登录已完成且通过测试（PROJECT_AUDIT #1） | 功能本身真实；但无建档链路导致真实新用户个人业务不可用（BIZ-02） | **A（功能成立）/ C（第一轮未把“无建档”定为缺陷）** | T4 BIZ-02 + 运行证据 |
| A-09 | 用户管理已完成（PROJECT_AUDIT #2） | RBAC/审计/末位管理员真实；但 `users` 缺结构化档案，V1.1 由 `personal_profiles` 承担，且无建档 | **A（管理功能）/ D（“已完成”对个人业务画像不完整）** | T4 §一、§五 |
| A-10 | 角色权限“部分实现”，`role_applications` 未用（PROJECT_AUDIT #3） | 本轮确认 `role_applications` 仍无路由/Service/UI；RBAC 本身已加强 | **A（第一轮成立）** | DATABASE_AUDIT #3、T4 §五 |
| A-11 | 知识库“已完成且通过测试”（PROJECT_AUDIT #4） | 入库/管理真实；但前端切片预览字段错名（FE-01），引用 1:1 夸大（RAG-01） | **B（功能主体成立，展示与引用未闭环）/ C（FE-01 漏报）** | T2、T5 |
| A-12 | 文档上传解析 600/100 切片已完成（PROJECT_AUDIT #5） | 真实实现；但按页独立切片跨页断裂、页间无重叠、无 OCR（RAG-07） | **D（未覆盖跨页质量；结论过绝对）** | T2 §1.1 |
| A-13 | RAG 检索“已完成且通过测试”（PROJECT_AUDIT #6） | 基础链路真实；但无文档级配额/Map-Reduce、无 BM25/Rerank、公共缺 ef_search、引用不可定位 | **B（主链路成立，完整语义未达）/ D（“已完成”夸大）** | T2 全篇 |
| A-14 | AI 对话“已完成且通过测试”；指出 max_input_chars 未接入、隐私旁路（PROJECT_AUDIT #7） | max_input_chars **现状已修复**（T6）；隐私旁路仍存在且有两条软旁路（AGT-06）；引用/拒答缺陷仍在 | **A（第一轮已识别）/ B（隐私旁路未解决）/ 现状变化（max_input_chars）** | `chat/router.py:138-142`、T3 §1.4 |
| A-15 | Agent 调度“部分实现”；SEQUENTIAL 不传前序输出（PROJECT_AUDIT #8-1） | 已实现 `prior_outputs` 累积，但仅新 `ConfigurableToolSkill` 消费；旧键 academic/service 不读 | **B（部分修复，旧主链路仍不接力）** | `orchestrator.py:548-565`、`configurable.py:218-223`、本轮 grep |
| A-16 | 自定义 Agent 无法执行（`_SKILL_BY_AGENT_KEY` 硬编码）（#8-3） | 现状 `build_skill(dto)` 已按 DTO/白名单构建，可参与调度（有边界：无白名单退化为文本 Agent） | **A（第一轮当时成立；现状已修复/过时）** | `skills/__init__.py:164-209`（本轮抽查） |
| A-17 | `duty_prompt/tool_whitelist/model_type` 运行期零影响（#8-2，D-01 已限定三项） | 现状三项均运行期生效（实时查询/映射白名单/透传模型） | **A（第一轮当时成立；现状已修复/过时）** | `registry.py:135-138`、`configurable.py:173-176,346-366`、`test_v11_agents.py:118-229` |
| A-18 | `/admin/agents/{id}/test` 为空探测（#8-4） | **仍未修复**：仍只判 enabled + 本地耗时 | **B（第一轮已指出，未解决）** | `admin_agents_router.py:285-311`（本轮抽查确认） |
| A-19 | 网关不支持 tools/tool_calls（#9-1） | 现状已支持 `tools/tool_choice`、非流式/流式 tool_calls 解析 | **A（第一轮当时成立；现状已修复）** | T3 §2.2、`gateway.py:113-176,575-716` |
| A-20 | `run_builtin_tools` 命中即 return（#9-2） | 仍存在，但已被 ToolRuntime 取代，仅确定性兜底；多工具连续调用由新引擎承担 | **A（第一轮成立）/ 现状已降级为设计保留** | T3 AGT-10 |
| A-21 | 无状态机/确认门控/写后验证（#13） | 现状已实现完整状态机 + 确认执行器 + 写后回查 | **A（第一轮当时成立；现状已修复）** | `task_service.py:41-59,735-745`、`executor.py:237-359` |
| A-22 | `agent_run_logs.message_id` 恒 None（#14） | 现状回填真实用户消息 ID（优先显式传入，缺省回查最新 user 消息） | **A（第一轮当时成立；现状已修复）** | `orchestrator.py:1146-1176`、`test_v11_agents.py:317-351` |
| A-23 | 管理后台 8 页，缺 AI 成本看板/demo reset（#12） | 现状 10 页，已含 `AdminAiUsagePage`、`AdminDemoResetPage` | **D（第一轮结论已过时，现状已变化）** | `App.tsx:168-169`、T5 §2.4 |
| A-24 | 前端 API 真实连接后端、无 Mock 数据（03 盘点 §一/§四） | 110/110 路径方法命中；无 mock 拦截器/假响应 | **A（成立）** | T5 §1/§4 |
| A-25 | “演示数据已在类型层标注 is_mock_data，不冒充真实”（03 盘点 §八） | 主体成立；但个人日程页课程表无标注（FE-02）、真实业务反被标 mock（BIZ-01） | **A（整体）/ D（1 处例外 + 反向错标）** | T5 FE-02、T4 BIZ-01 |
| A-26 | 前端无 Vitest/Jest 单元测试（#69/#102） | 成立，`package.json` 无 vitest/jest 与 test 脚本 | **A** | T1、T5 |
| A-27 | 管理后台全部有 `require_roles("ADMIN")` 守卫与操作审计（#12） | 成立（39 个管理端点 + 路由器级依赖，无裸奔）；审计覆盖写操作，但 demo reset/对账无审计（BIZ-07） | **A（守卫）/ B（审计缺口）** | T4 §五、T5 §5.2 |
| A-28 | 移动端/压测/HTTPS/浏览器 E2E 未执行（L102、05 §三） | 本轮同样未执行 | **E（未验证，维持）** | T1 §五 |
| A-29 | 依赖 CVE 未扫描（05 §一） | 本轮未联网扫描 | **E（未验证）** | T6 §6.2 |
| A-30 | 引用无独立“可信度评分”字段（05 R-07） | 成立，属增强项 | **A（第一轮已列，非缺陷）** | T6 §3.3、T2 §3.4 |

### 3.2 CURRENT_AGENT_ANALYSIS（Agent 能力十问）

| # | 第一轮断言 | 本轮独立核验结果 | 判定 | 证据 |
|---|---|---|---|---|
| B-01 | “当前不存在真正 Agent，本质分类器 + 固定 RAG + 提示词模板”（第 1 问） | 现状已是可运行受控多 Agent 执行器（Function Calling/工具循环/写闭环/状态机）；但仍非开放式 ReAct 自主规划 | **A（第一轮当时成立）/ 现状已显著升级（D 对现状不再准确）** | T3 §八 |
| B-02 | 无任务规划，仅“意图→静态 Agent 列表”（第 3 问） | 现状有六场景规则 + 六 Agent + 工具计划，但仍非动态多步依赖拆解（学习计划由规则/工具模板完成） | **B（部分改进，核心仍受限）** | T3 §1.3、`intent_router.py:168-237` |
| B-03 | 无 LLM Function Calling（第 4 问） | 现状已实现 tools 透传、tool_calls 解析、最多 4 轮工具循环 | **A（第一轮当时成立；现状已修复）** | T3 §2.2/§3.2 |
| B-04 | SEQUENTIAL 不传递前序输出（第 5 问） | 已部分修复，但旧键核心 Skill 仍不消费 | **B（未完全解决）** | A-15 |
| B-05 | 无执行状态管理（第 7 问） | 现状完整状态机 + 确认 + 恢复（恢复语义不完整 AGT-09） | **A（第一轮当时成立；现状已修复）/ B（恢复半闭环）** | T3 §3.3/§3.4 |
| B-06 | 无工具权限控制（第 9 问） | 现状三层校验（注册表 + allowed_tools + role），身份强绑定；但 Agent 级 allowed_roles 不生效 | **A（第一轮当时成立；现状已修复）/ B（Agent 级授权缺口）** | T3 §3.2、AGT-05 |
| B-07 | 无法验证实际执行结果（第 10 问） | 现状执行器写后回查、`verification_passed` 三态、失败补偿与对账标记均真实 | **A（第一轮当时成立；现状已修复）** | `executor.py:485-592`、`test_v11_confirm_executor.py:128-327` |
| B-08 | 调度中心不基于角色路由/鉴权（D-05） | 现状仍不基于角色路由；角色仅透传 + 工具级鉴权 | **A（成立）/ B（AGT-05）** | T3 §2.3 |
| B-09 | 隐私拦截为“命中词典/正则确定性拒答”，但存在旁路与未覆盖表述（D-02 修正） | 本轮确认两条软旁路仍在 | **B（第一轮已指出，未解决）** | T3 AGT-06 |
| B-10 | `MAX_AGENT_ROUNDS=3` 仅候选截断，非 ReAct（L-04） | 成立，且新工具循环另有 `_MAX_TOOL_ROUNDS=4` | **A** | T3 §2.1 |

### 3.3 DATABASE_AUDIT（表/隔离/演进）

| # | 第一轮断言 | 本轮独立核验结果 | 判定 | 证据 |
|---|---|---|---|---|
| C-01 | 18 表 `tenant_id` 覆盖 16/18，例外 tenants、messages（R2 修正） | 【运行证据】当前 37 业务表中 35 张含 `tenant_id`；例外 tenants（合理）与 messages（仍缺） | **A（第一轮已修正，口径成立并延伸）** | T4 §3.1 只读 SQL |
| C-02 | `messages` 无 tenant_id，属真实隔离弱点（待验证） | 本轮确认无 tenant_id、`get_owned_conversation` 只比 user_id；当前单租户不可利用，结构性弱点仍在 | **A（第一轮判断正确）/ B（未解决）** | `chat/models.py:39-65`、`chat/service.py:97-104` |
| C-03 | “不支持用户级数据隔离；个人文档/偏好/记忆/任务/日程无表” | V1.1 已新增 personal_* 8 表并实现 owner 隔离 | **A（第一轮当时成立；现状已实现，过时）** | T4 §一/§四 |
| C-04 | 18 → V1.1 新增 19 → 合计 37 | 【运行证据】37 业务表 + alembic_version；head 0005 | **A** | T1 只读 SQL |
| C-05 | V1.1 新增表一律带 tenant_id，不得沿用 messages 间接归属 | 35/37 含 tenant_id，新增表均显式带；messages 仍例外 | **A（新增表符合；存量 messages 仍缺）** | T4 §3.1 |
| C-06 | `quota_policies.max_input_chars` 未接入请求校验 | 现状已接入（路由层预检 400） | **A（第一轮当时成立；现状已修复，过时）** | `chat/router.py:138-142`、T6 §4.3 |
| C-07 | `agent_run_logs.message_id` 恒 NULL | 现状回填用户消息 ID | **A（第一轮当时成立；现状已修复，过时）** | A-22 |
| C-08 | 无个人档案表；V1.1 应建 `personal_profiles` | 已建表，但**无建档链路**，真实新用户无行 | **A（表已建）/ C（第一轮未预见“有表无建档”）** | T4 BIZ-02 |
| C-09 | `get_current_tenant` 固定默认租户、缺租户选择入口 | 成立，并进一步发现写隔离缺口（对账无 tenant 过滤、Redis 键无租户） | **A（第一轮已列）/ C（本轮扩展）** | T4 BIZ-05/06 |
| C-10 | 审计 IP 采集仅 knowledge/ai_gateway 两处未复用共享函数 | 成立；共享函数本身信任 XFF 首跳，构成 SEC-04/SEC-12 更上层风险 | **A（第一轮成立）/ C（本轮新增 XFF 风险）** | T6 SEC-04/12 |

### 3.4 V1.1_INDEPENDENT_REVIEW_DIFF（规划差异与阻断）

| # | 第一轮断言 | 本轮独立核验结果 | 判定 | 证据 |
|---|---|---|---|---|
| D-01 | 137 passed 独立复跑成立、exit 0 | 历史成立；当前 261 | **A（历史）/ 现状变化** | A-01 |
| D-02 | 规划 5 项阻断（S-01 迁移顺序、S-02 事务契约、S-03 确认旁路、S-04 幂等索引、S-05 学生通知视图） | 现状：迁移 0003/0004/0005 已落地、表存在（S-01 已消解）；执行器自建事务 + 行锁（S-02 已修复）；`business_notification_recipients` + notification_router 已有学生通知视图（S-05 已落地）；S-03/S-04 属 API 文档层，未逐条复核 | **A（S-01/S-02/S-05 现状已解决）/ E（S-03/S-04 需文档级复核）** | T1 迁移/表快照、T3 §3.3、T4 §一 |
| D-03 | 原汇报 1 处事实错误（18 表 tenant 全覆盖）、1 处超证据（备用同源 DeepSeek） | 现文档已修正为 16/18；备用异构仍未验证 | **A（已修订）/ E（异构容灾未验证）** | C-01、T1 §3.3 |
| D-04 | 新增安全缺口：隐私拦截旁路（D-02） | 本轮确认仍存在 | **B（已指出未解决）** | B-09 |
| D-05 | 方案文档尚不可作为开发输入 | 现状代码已按修订后方案落地（V1.1 stage5），文档是否全部同步未复核 | **E（需文档一致性复核）** | 本轮范围外 |

### 3.5 验证表小结

- **A（正确且已验证/历史成立）**：A-01/02/03/05/06/08/09/10/24/26/30、B-01(当时)/B-10、C-01/03/04/05/06/07/08/09/10、D-01/02/03 等；其中 **6 项属“第一轮当时成立、现状已修复/已过时”**（A-16/17/19/21/22/23、B-03/05/06/07、C-06/07）。
- **B（已指出未解决/部分解决）**：RAG 引用一致性、拒答引用、跨文档、ef_search、SEQUENTIAL 旧键、`/test` 伪探测、隐私旁路、`messages` tenant、demo reset 审计、Agent allowed_roles、恢复语义。
- **C（第一轮遗漏）**：FE-01 切片预览失效、FE-02 课程表未标注、BIZ-01 真实写入 mock 错标、BIZ-03 业务只写不读、BIZ-06 Redis 键无租户、SEC-04 XFF、SEC-05 TOCTOU、SEC-07/AGT-04 费用放大、RAG-03 tool_results 未沙箱、RAG-14 公共查重等。
- **D（第一轮判断不准确/夸大/过时）**：“无 P0/P1 阻断”“RAG/AI 已完成”“引用卡片与编号 1:1”“32 题 3 专项通过”“管理后台 8 页”等。
- **E（需真实运行才能确认）**：32 题正式评测、真实模型/Embedding 端到端、Playwright E2E、浏览器/移动端、压测、HTTPS、异构容灾、HNSW EXPLAIN、CVE 扫描、demo reset 实际删除范围。

---

## 四、新发现问题清单（去重合并 T1~T6）

> 严重度：**阻断**（P0，可能造成用户可见错误/数据损失/真实用户不可用）；**高**（P1）；**中**（P2）；**低**（P3）。ID 保留各子报告原编号，便于回溯；“与第一轮关系”：新增 / 已指出未解决 / 已指出部分修复 / 夸大修正 / 已过时。

### 4.1 阻断 / 高 / 中高（逐条）

| ID | 领域 | 严重度 | 摘要 | 证据 | 与第一轮关系 | 建议 |
|---|---|---|---|---|---|---|
| RAG-01 | RAG/知识库 | **阻断** | 答案正文【资料N】无后校验；历史 15/32 题编号越界，正文引用卡片无法对应 | 【代码】`skills/base.py:48-67`、`campus_rag.py:73-82`；【运行证据（历史）】`stage7_eval_32_final.json`（本轮复算 15 题） | 夸大修正（第一轮“1:1 已实现”） | 生成后解析正文编号并剔除/重映射；或强制结构化引用 ID；补“构造假编号必须失败”回归 |
| BIZ-01 | 业务/数据 | **阻断** | 真实业务写入默认 `is_mock_data=true`，demo reset 按 mock 删除→真实报修/通知/申请被整批删；全站将真实业务标为模拟 | 【代码】`campus_sim/models.py:59…484`、`personal_tools.py:1326-1340,1458-1476,1539-1556`、`seed_data.py:456-499`、`demo_router.py:48-64` | 新增（第一轮仅提“缺演示数据管理界面”） | 四个真实写入路径显式 `is_mock_data=False`；`_purge_demo` 增加 `mock_data_source='SEED'`/demo 用户限定；补“reset 保留真实行”回归 |
| BIZ-02 | 业务/可用性 | **阻断** | 注册/建号不建档，真实新用户 GET profile 恒 404→课表/考试/成绩/班级通知全空 | 【代码】`auth/service.py:61-79`、`users/service.py:147-158`、`profile_service.py:92-93`、`seed_data.py:645-700`；【运行证据】真实注册学生无档案 | 已指出未解决（#1 仅列为“暂无初始化创建”） | 注册/建号后自动建档（学生无班级、教师无课程），或提供管理员建档端点 + 前端引导；补“新用户空态而非 500”验收 |
| SEC-04 | 安全 | **高（待验证）** | 登录/注册限流按可伪造 XFF 首跳，无信任代理白名单、无账号级锁定→防爆破可失效；审计 IP 可伪造 | 【代码】`common/deps.py:28-38`（本轮抽查）、`auth/router.py:25,45-47,72-74,64-83`、`deploy/Caddyfile:1-40` | 判断不准确（第一轮视为“10 次/分合规”） | Caddy `header_up X-Forwarded-For {remote_host}` 覆盖；应用只信任代理白名单；加账号+IP 双维失败锁定；部署抓包验证 |
| AGT-02 | Agent/路由 | **高（条件性）** | 仅 6 Agent 种子时旧键被过滤→items 空→静默降级 general（无检索/无依据拒答），ACADEMIC/CAMPUS_LIFE/SERVICE_GUIDE/HYBRID 主链路失效 | 【代码】`intent_router.py:315-331`、`orchestrator.py:287-295,332-334`、`seed_agents.py:15-127` | 新增（第一轮把降级 general 视为“启停生效证据”） | `derive_plan` 与六 Agent 键对齐；启动/运行“注册表覆盖度自检”告警；补“仅 6 Agent 种子上 ACADEMIC agents≠general”回归 |
| RAG-02 | RAG/引用 | **高** | 拒答回答仍下发引用卡片（至少 Q12/Q13/Q22/Q23/Q27） | 【运行证据（历史）】同 JSON；【代码】`core/config.py:36`、`base.py:48-67` | 新增（第一轮漏报） | 拒答判定后抑制/标注引用；阈值分层或引入相关性判定；补“拒答无引用”回归 |
| FE-01 | 前后端 | **高** | 管理端知识库详情切片预览永远为空（前端 `chunks`/`token_count` vs 后端 `chunk_previews`） | 【代码】`frontend/src/api/adminKnowledge.ts:59,64`、`AdminKnowledgePage.tsx:999-1004`、`knowledge/schemas.py:78`（本轮抽查） | 新增 | 前端改读 `chunk_previews`；删除/补 `token_count`；加字段名契约检查 |
| BIZ-03 | 业务/契约 | **中高** | 学生报修/奖学金“只写不读”，教师作业管理无端点；提交后无进度入口 | 【代码】`student_router.py`（仅 6 端点）、`teacher_router.py`、`personal_tools.py:1431-1495`；`V1.1_API_DESIGN.md:259-261,265-268,318` | 新增（第一轮未核对新增端点契约） | 补 `GET /student/repair-orders|applications`、`POST /student/scholarship-check`、教师作业端点、后台派单；或正式修订 API 契约 |
| AGT-01 | Agent/串行 | **中高** | SEQUENTIAL 前序输出只对新 Skill 生效；旧键 academic/service 不读 `prior_outputs`→办事指南串行丢前序 | 【代码】`orchestrator.py:548-565`、`configurable.py:218-223`、`academic.py:39-40`、`service.py:48-49`（本轮 grep）、`test_v11_agents.py:235-274` | 已指出部分修复 | `derive_plan` 改六 Agent 键，或旧 Skill 消费 `prior_outputs`；补真实旧键串行断言 |

### 4.2 中 / 中低（逐条）

| ID | 领域 | 严重度 | 摘要 | 证据 | 与第一轮关系 | 建议 |
|---|---|---|---|---|---|---|
| RAG-03 | RAG/注入 | 中 | `ctx.tool_results` 未 escape/未包 untrusted 直接进 system→提示注入面 | 【代码】`configurable.py:206-207`、`campus_rag.py:51-52`、`service.py:48-49`、`public_tools.py:155-165` | 夸大修正（“防注入沙箱”覆盖不全） | 统一 escape + `<untrusted_tool_results>`；系统规则声明不可信；补注入回归 |
| RAG-04 | RAG/综合 | 中 | 无文档级配额/Map-Reduce/多轮检索，单篇长文档可占满 top_k，跨文档不可控 | 【代码】`orchestrator.py:1069-1090,831-858`、`campus_rag.py:39-63` | 判断不准确（“跨文档聚合”隐含完整能力） | 每文档限 1~2 chunk 高分保留 + 文档级 Map 摘要→Reduce |
| RAG-05 | RAG/检索 | 中 | 公共检索未设 `hnsw.ef_search`（个人设 100），召回偏弱 | 【代码】`knowledge/retriever.py:38-96`、`orchestrator.py:1092-1142`、`personal/retriever.py:43-50,101` | 新增 | 公共检索 `SET LOCAL hnsw.ef_search`；EXPLAIN 验证命中 |
| RAG-06 | RAG/工程 | 中 | `UnifiedKnowledgeRetriever` 无业务调用（死代码），编排层复刻归并且 `is_strong` 恒 False | 【代码】`personal/retriever.py:152-241`、`orchestrator.py:985-1013` | 新增 | 抽取单一归并实现或删除死代码；补归并单测 |
| RAG-07 | RAG/入库 | 中 | 按页独立切片、页间无重叠、短页碎片；PDF 表格/多栏丢失；无 OCR | 【代码】`chunker.py:86-97`、`parsers.py:54,16,98-103` | 夸大修正（“600/100 已完成”未覆盖跨页） | 跨页拼接后再切（保留页码映射）；合并短块；表格按 block 提取；补切片质量测试 |
| RAG-08 | RAG/引用 | 中 | `Citation` 无 chunk_id/page_number，个人文档无 URL→引用不可回溯页码 | 【代码】`types/index.ts:55-66`、`base.py:54-62`、`personal/retriever.py:53-62` | 夸大修正（“来源引用已真实实现”） | citations 增 chunk_id/page_number；个人库加文档详情深链；snippet 去前缀 |
| AGT-03 | Agent/探测 | 中 | `/agents/{id}/test` 仍为伪探测（只判 enabled + 本地耗时） | 【代码】`admin_agents_router.py:285-311`（本轮抽查）、`tests/test_agents_admin.py:281-302` | 已指出未解决 | 探测改为 build_skill + 白名单/角色校验（可选最小 LLM 探活）；测试断言失败原因枚举 |
| AGT-04 | Agent/配额 | 中 | 工具轮与 Master 均以 CHAT 记账→单条消息最多 4~5 次额度；`_used_today` 按行数统计 | 【代码】`quotas/service.py:117-129`（本轮抽查）、`configurable.py:243-260`、`orchestrator.py:808-812` | 新增 | 工具轮/合并改用非计数 usage_type 或按 message 去重；补额度回归 |
| AGT-05 | Agent/授权 | 中 | `agent_registry.allowed_roles` 运行期零使用，Agent 级角色授权不生效 | 【代码】`registry.py:39,56`、`admin_schemas.py:12-23`、`runtime.py:386` | 部分修复（工具级已实现） | `resolve_plan` 增 `user.role ∈ dto.allowed_roles`；管理端暴露字段；补“学生请求 teacher_agent 被拒”测试 |
| AGT-06 | Agent/隐私 | 中 | 隐私拦截两条软旁路（指代短问句跳过 quick_route；scene 先于 PRIVATE） | 【代码】`intent_router.py:152-164,355,346-348,182-192,301-302` | 已指出未解决 | PRIVATE 判定提前至 `route_intent` 最前（SIM 白名单例外）；LLM 结果再跑 `_PRIVATE_PATTERNS` 二次校验 |
| AGT-07 | Agent/SSE | 低中 | 工具轮 assistant 文本 delta 被丢弃；`stream=false` 丢弃 tool_call/confirmation→拿不到 nonce | 【代码】`configurable.py:243-272`、`service.py:574-595` | 新增 | 工具轮 buffered 文本透出；非流式响应增 `confirmation` 字段 |
| AGT-08 | Agent/死代码 | 低 | `AgentOrchestrator.run_read_tools` 等约 120 行无调用方，与 ToolRuntime 并行 | 【代码】`orchestrator.py:673-790` | 新增 | 删除/标注 deprecated + 残留告警 |
| AGT-09 | Agent/恢复 | 中低 | 超时回收置 failed 但不标 needs_reconciliation、不写执行记录→崩溃窗口留下业务行 + failed 任务无对账信号 | 【代码】`task_service.py:788-829`、`executor.py:634-671` | 已指出部分修复（第一轮“无状态机/恢复”） | reap 置 `needs_reconciliation=true` + 回收记录；补“提交后崩溃”模拟测试 |
| AGT-10 | Agent/兜底 | 低 | `run_builtin_tools` 仍命中首个即 return（datetime 与数学同时出现只注入一条） | 【代码】`service.py:213-232` | 已指出（设计保留） | 若保留兜底则合并多条；否则文档标注“仅确定性兜底” |
| AGT-11 | Agent/持久化 | 低 | tool_call/confirmation 帧不落库，历史会话回看无工具轨迹 | 【代码】`chat/schemas.py:44-53`、`service.py:490-493` | 新增 | assistant 消息存脱敏工具摘要或前端按 task_id 关联任务中心 |
| AGT-12 | Agent/测试 | 低 | 测试真实性缺口（伪探测、SSE 前三例 mock、`_persist_partial` 零覆盖、串行探针偏差） | 见 T3 §六 | 新增 | 补“真实编排整链”“断连持久化”用例 |
| BIZ-04 | 隔离 | 中 | `messages` 无 tenant_id；`get_owned_conversation` 只比 user_id | 【代码】`chat/models.py:39-65`、`chat/service.py:97-104`；【运行证据】35/37 表有 tenant_id | 已指出未解决 | `messages` 增 tenant_id，或消息查询强制 JOIN conversations 并校验租户；补跨租户会话用例 |
| BIZ-05 | 隔离 | 中 | `get_current_tenant` 固定默认租户；tickets/chat 用默认租户；对账 UPDATE 无 tenant 过滤 | 【代码】`deps.py:60-70`、`tickets/router.py:35,59,110,132`、`chat/router.py:68`、`task_service.py:804-816` | 已指出（第一轮只提缺选择入口） | 统一 `current_user.tenant_id`；reap 增 tenant 参数；管理端按本租户调用 |
| BIZ-06 | 隔离 | 中 | Redis 业务序列键（工单号/报修号）无租户前缀→多租户共享水位/号段漂移 | 【代码】`tickets/service.py:27,201-205`、`personal_tools.py:1421-1427` | 新增 | 键加租户前缀 `{tid}` |
| BIZ-07 | 审计 | 中 | demo reset 与对账不写审计（仅 logger）；运行库无 DEMO_RESET | 【代码】`demo_router.py:59-64`、`personal/admin_router.py:75-88`；【运行证据】audit_logs 动作集合 | 新增 | 重置/对账写 `AuditService`（counts/阈值/操作人/IP）同事务 |
| BIZ-08 | 业务/契约 | 中低 | 班级通知无置顶/到期/下架字段；置顶仅 ADMIN；教师无编辑公告入口 | 【代码】`campus_sim/models.py:383-428`、`notices/service.py:195-196`、`frontend/src/api/notices.ts` | 已指出 | 明确 PRD P1 归属；补字段或移除预期；补教师编辑 UI |
| SEC-05 | 安全/配额 | 中 | 聊天日配额 TOCTOU，并发可超发 | 【代码】`quotas/service.py:55-64,117-129`（本轮抽查）、`chat/service.py:406-428` | 新增 | Redis `INCR+EXPIRE` 原子占位或 DB 行锁计数；失败补偿 |
| SEC-07 | 安全/费用 | 中 | 单次对话放大 4~6 次计费调用，无 token/成本上限（与 AGT-04 同源） | 【代码】`chat/service.py:340-342,383-393,421-427`、`orchestrator.py:538-669,792-829` | 部分涉及（第一轮只提成本看板） | 每请求/每用户 token 或成本预算；子调用纳入成本统计 |
| SEC-01 | 安全/JWT | 中 | `JWT_SECRET` 仅校验非空，不校验长度/熵；decode 未强制 exp/iat/sub | 【代码】`core/config.py:58-72`、`security.py:60-82` | 部分不符（第一轮只记 HS256） | 启动断言 `len>=32` 且拒弱值；补 `require` 声明 |
| SEC-03 | 安全/JWT | 中 | `user_revoked` TTL 固定 24h，与可调 token 有效期耦合 | 【代码】`users/service.py:30,277-295`、`config.py:30` | 新增 | 吊销 TTL 取 token TTL 或 token 版本号 |
| SEC-02 | 安全/存储 | 中 | Bearer token 存 localStorage，XSS 即全量接管 | 【代码】`frontend/src/api/client.ts:10,26-40`、`stores/authStore.ts:18-29` | 新增 | 生产改 HttpOnly+Secure+SameSite Cookie（配 CSRF）或缩短有效期 |
| SEC-09 | 安全/上传 | 中 | 仅扩展名校验，无 MIME/magic bytes；不可信 PDF/DOCX 交 worker 解析 | 【代码】`knowledge/service.py:221-223`、`personal/knowledge_service.py:67-71`、`knowledge/tasks.py:89-97` | 部分一致（第一轮只记扩展名） | magic bytes 校验；worker 非 root/无外网；限制解析页数 |
| SEC-11 | 安全/SSRF | 中 | `NET_GUARD_ALLOW_HOSTS` 在 `ENV!=prod` 放行私网/回环 | 【代码】`core/net_guard.py:64-69,128-141` | 部分不符（第一轮称 SSRF 完整） | 生产启动断言 prod 且禁用 allowlist |
| SEC-14 | 部署/镜像 | 中 | 生产镜像 root 运行、基础镜像未固定 digest、依赖无 lock | 【代码】`backend/Dockerfile:1-25`、`pyproject.toml:10-30` | 新增 | 非 root USER；digest 固定；引入 uv.lock/pip-compile hash |
| SEC-15 | 部署/备份 | 中 | 备份明文落盘、无加密、目录权限缺失 | 【代码】`deploy/scripts/backup.sh:7,16,30-44` | 新增 | `umask 077`/`chmod 700` + 加密（age/gpg）+ 异机；日志分目录 |
| SEC-28 | 安全/特权 | 中 | ADMIN 可将已解密 API Key 指向任意公网地址并触发 test/chat | 【代码】`ai_gateway/service.py:185-242`、`gateway.py:571-575` | 新增 | 生产限制 `base_url` 域名白名单 |
| SEC-29 | 部署/环境 | 中 | `.env.example`/当前 `.env` 默认 `ENV=dev`，带入生产会开 allowlist/DEBUG | 【代码】`.env.example:7`；【运行证据】`.env` 实测 dev；`core/logging.py:83` | 新增 | 生产 compose 显式 `ENV=prod` + 启动断言 + CI 校验 |
| SEC-30 | 依赖 | 中 | 依赖无锁定/未联网审计（前后端） | 【代码】`pyproject.toml:10-30`、`Dockerfile:13-17`、`package-lock.json` | 新增 | 后端 lock+hash；接入 OSV/npm audit/pip-audit 门禁 |
| SEC-25 | 性能 | 低 | 会话详情全量消息无分页 | 【代码】`chat/service.py:124-130`、`chat/router.py:85-90` | 新增 | 加 limit/offset 或默认最近 N 条 |
| FE-02 | 前后端/演示边界 | 中 | 个人日程页把演示课程当真实课表展示且无标注 | 【代码】`schedule_service.py:110-121,329-351`、`PersonalSchedulePage.tsx:382` | 判断不准确（“演示数据已标注”对课程表不成立） | `CourseBlockOut` 增 `is_mock_data` + Badge；或标题改“演示课表” |
| FE-03 | 前后端/任务 | 中 | 任务创建/编辑/手动完成无前端入口；`updateTask` 函数缺失 | 【代码】`api/personal.ts:122-132,385-391`、`task_router.py:117-193` | 新增 | 明确“仅 Agent 产生”则删死代码；否则补入口与 updateTask |
| FE-04 | 前后端/管理 | 中低 | 管理端档案维护、任务对账无页面入口 | 【代码】`api/adminPersonal.ts:26-42`、`personal/admin_router.py:59-88` | 新增 | 补页面入口或标注“仅运维脚本” |
| FE-05 | 前后端/师生 | 中低 | 学生/教师 4 个薄转发确认端点无 UI 入口，只能走聊天确认卡 | 【代码】`api/student.ts:95-116`、`api/teacher.ts:61-86` | 新增 | 确认“演示台只读”是否产品意图；否则补入口 |

### 4.3 低风险合并清单（保证 T1~T6 全覆盖，不逐条展开）

| 合并ID | 领域 | 严重度 | 覆盖问题 | 说明/建议 |
|---|---|---|---|---|
| RAG-LOW | RAG/知识库 | 低 | RAG-09 knowledge_agent 工具在主路由基本不可达；RAG-10 guide 全文无截断且不作为 citation；RAG-11 无上下文 token 预算；RAG-12 指南兜底字符重叠（虚字计分、0.50 硬编码）；RAG-13 个人检索降级 `partial` 不透传；RAG-14 公共库写 hash 不查重；RAG-16 扫描件仅拦截无 OCR；RAG-17 引用一致性/拒答引用/跨文档测试缺口 | 对应 T2 §七；建议按“检索质量—引用可信—测试防护”三批收敛 |
| AGT-LOW | Agent/工具 | 低 | AGT-07/08/10/11/12（见 4.2 已逐条：07/08/10/11/12 均列） | 已逐条列出，此处仅汇总索引 |
| BIZ-LOW | 业务/隔离 | 低 | BIZ-09 notices=0/faqs=0 内容未运营；BIZ-10 个人敏感读取无审计；BIZ-11 demo 用户任务/日程删除不看 mock；BIZ-12 跨租户/真实写入非 mock 等测试盲区 | 部署脚本补内容初始化；读取审计；补三类回归 |
| FE-LOW | 前后端 | 低 | FE-06 agent 单体日志无入口；FE-07 创建通知置顶被丢弃；FE-08 配额 0 值前端校验缺失；FE-09 类型声明偏差（QuotaPolicy.id 幻影、PUT void vs list、字段缺失）；FE-10 详情端点无入口；FE-11 SSE 无重连/续传；FE-12 403 无专门引导；FE-13 must_change_password 不强制；FE-14 重复 API 封装；FE-15 tool_call 仅按 tool_name 合并；FE-16 第一轮管理页数过时；FE-17 第一轮“无 Mock”整体成立、课程表例外 | 建议以 OpenAPI 生成类型消除手工漂移；FE-15 用 call_id/最近未闭合 start |
| SEC-LOW | 安全/部署 | 低 | SEC-06 滑窗用客户端时钟；SEC-08 公共上传先全量读后校验；SEC-10 文件名原样展示；SEC-12 审计 IP 共用可伪造 XFF；SEC-13 Caddy 无 CSP/Permissions-Policy；SEC-16 restore `--clean` + FORCE 可跳过确认；SEC-18 探针异常可能含 DSN；SEC-19 助手历史/个人记忆未包 untrusted；SEC-20 rewritten_query 未限长；SEC-27 优雅关闭未配置；SEC-31 health 公开依赖状态；SEC-32 无全局请求体上限；SEC-33 无 TrustedHostMiddleware | 上线前至少完成 SEC-13（CSP）、SEC-27（graceful）、SEC-33（TrustedHost）；其余按迭代 |
| SEC-VERIFY | 安全/性能（核实或待验证） | — | SEC-17 开发端口暴露（生产已隔离）；SEC-21 safe_calculate（无绕过）；SEC-22 SQL 注入（全参数化）；SEC-23 Markdown XSS（已净化，CVE 待验证）；SEC-24 SSE 容量（未验证）；SEC-26 HNSW 命中/tenant 预过滤（待验证） | 不作为缺陷计数；需补压测/CVE/EXPLAIN 证据 |

> **清单完整性声明**：T2 的 RAG-01~17、T3 的 AGT-01~12、T4 的 BIZ-01~12、T5 的 FE-01~17、T6 的 SEC-01~33 均已在本章主表或合并表中出现；T1 的运行/基线类发现已并入第三章验证表与附录。合计去重后：**阻断 3 项、高 5 项、中高 2 项、中 26 项、中低 5 项、低/合并 5 组（约 50 个低项）**。

---

## 五、核心能力真实实现程度（对应《交叉审计.doc》四、核心竞争力 6 问）

> 判定四态：**真实实现 / 部分实现 / 模拟实现 / 未实现**；百分比为“相对完整对外承诺”的实现度，依据代码证据 + 运行证据综合估算，不含未验证能力。

| # | 核心问题 | 判定 | 实现度 | 关键证据与理由 |
|---|---|---|---|---|
| 1 | **是否真正解决校园信息分散？** | **部分实现** | **约 55%** | 【运行证据】36 份官方语料全部 READY、713 chunks；【代码证据】分类检索 + 强门 + 全库归并（`orchestrator.py:951-959,1069-1090`）真实。缺口：无文档级配额（单篇长 PDF 可占满席位）、无多轮检索、无 BM25/Rerank、公共缺 `ef_search`；“把分散信息一次收齐”只在短文档/单主题下稳定。 |
| 2 | **是否整合多来源？** | **部分实现** | **约 50%** | 多文档同 prompt 聚合真实（`prompts.py:89-124`）；多 Agent 答案级 Master 合并真实（`orchestrator.py:792-829`）。缺口：无文档级 Map-Reduce/摘要；`info_digest` 仅确定性抽取不跨文档；guide 全文参与回答但不作为引用来源（RAG-10）；FAQ/notices 未接入检索链；“多来源”更多是“多 chunk 同 prompt”，不是“多文档结构化综合”。 |
| 3 | **复杂信息是否转为完整、易懂答案？** | **部分实现** | **约 50%** | 有意图路由 + 分类召回 + 多 Agent 合并 + 单 H1 输出；但无文档级综合、无上下文预算、引用编号与答案不一致（历史 15/32 越界）、拒答仍展示引用，用户拿到的“完整答案”可信度不稳定。 |
| 4 | **能否直接给可信依据而非让用户回官网？** | **部分实现** | **约 55%** | citations 确由真实检索命中生成、编号与 `<doc index>` 在代码层 1:1（有测试）；但正文【资料N】无后校验、历史 15/32 越界、拒答带引用（至少 5 题）、引用只能定位到文档级（无 chunk/页码，个人文档无 URL）→ “可点、可核”仍未闭环，用户仍需回官网核对的情形真实存在。 |
| 5 | **是否基于身份提供个性化服务？** | **部分实现** | **约 50%** | 身份强绑定真实（ToolRuntime 丢弃 LLM 身份入参、`user_id+owner_id+tenant_id` 三重过滤、个人知识库 owner 隔离）；学生/教师演示台、个人档案/记忆/偏好/任务/日程真实。缺口：**无建档链路**（真实新用户个人业务全空）、`allowed_roles` 不参与 Agent 调度、角色不参与路由、真实教务/学工未对接（`sim_*` 模拟）。“个性化”在 8 个演示账号上成立，对新注册用户基本不可用。 |
| 6 | **能否通过 Agent 完成真实业务任务？** | **部分实现（演示账号内为真实闭环）** | **约 60%** | Function Calling + ToolRuntime + 写→确认→执行→写后验证 + 状态机均真实（`configurable.py`、`executor.py:237-592`、`task_service.py:41-59`），报修/班级通知/学习计划在演示账号可真实落库并回查；测试真实 DB/事务。缺口：真实写入被标 mock（BIZ-01）、业务只写不读（BIZ-03）、串行接力旧键丢失（AGT-01）、额度放大（AGT-04）、仅演示数据源。 |

### 总体真实能力评分

> **综合真实能力：约 55/100（区间 50~60）—— “真实可运行的演示级/内测级能力”，未达到对外承诺的“生产可信校园助手”。**
>
> 评分不是对“是否伪 AI”的否定：大模型、向量检索、Function Calling、工具执行、写后验证都是真实的；扣分集中在**可信依据（引用一致性/可定位性）**、**跨文档综合**、**真实用户可用性（建档/真实数据/业务回读）**与**生产化（安全/压测/可复现构建）**四类“最后一公里”。

---

## 六、高优先级风险清单（Top 10）

| 排名 | ID/风险 | 严重度 | 可利用性/触发条件 | 影响面 | 是否已证实 | 证据 |
|---|---|---|---|---|---|---|
| 1 | **RAG-01 引用编号越界** | 阻断 | 任意 RAG 问答即可触发（模型自由生成正文编号） | 全部带引用答案的用户可信度；“点引用核对原文”承诺失效 | **已证实（历史运行 + 代码无后校验）** | `base.py:48-67`；历史 JSON 15/32 |
| 2 | **BIZ-01 真实业务被标 mock、demo reset 可删真实数据** | 阻断 | 管理员执行 `POST /admin/demo-env/reset`（正常运维动作） | 真实报修/班级通知/奖学金申请/收件明细**永久丢失**；真实数据被全站标“模拟” | **已证实（代码）** | `campus_sim/models.py` 默认 true；`personal_tools.py` 写入未置 false；`seed_data.py:456-499` |
| 3 | **BIZ-02 真实新用户无档案** | 阻断 | 任一自助注册学生/新建教师登录后访问个人业务 | 档案 404、课表/成绩/考试/班级通知全空；真实用户无法完成核心业务 | **已证实（代码 + 运行：真实注册学生无档案行）** | `auth/service.py:61-79`；`profile_service.py:92-93` |
| 4 | **SEC-04 登录限流可伪造 XFF** | 高 | 攻击者伪造 `X-Forwarded-For` 首跳 + 弱口令/撞库 | 登录/注册防爆破失效，账号被在线爆破；审计 IP 失真 | **待验证（需部署抓包；代码路径已确认）** | `deps.py:28-38`（本轮抽查）；`Caddyfile` 未覆盖 |
| 5 | **AGT-02 仅 6 Agent 种子时静默降级 general** | 高（条件性） | 租户只跑 `seed_v11_demo`（缺旧键 Agent）即触发 | ACADEMIC/CAMPUS_LIFE/SERVICE_GUIDE/HYBRID 无检索、无依据拒答，核心问答大面积失效且无告警 | **代码已证实，需运行确认具体租户形态** | `intent_router.py:315-331`；`orchestrator.py:287-295,332-334` |
| 6 | **RAG-02 拒答仍展示引用** | 高 | 弱相关命中（阈值 0.45）且模型选择拒答 | 用户看到“未检索到”却出现引用卡片，误导且削弱可信度 | **已证实（历史运行）** | 历史 JSON Q12/Q13/Q22/Q23/Q27；`config.py:36` |
| 7 | **FE-01 知识库切片预览失效** | 高 | 管理员查看任一文档详情 | 知识库运维无法核验切片质量；“共 N 个”永不显示 | **已证实（代码；build 不报错）** | `adminKnowledge.ts:59,64` vs `schemas.py:78` |
| 8 | **SEC-05 + AGT-04/SEC-07 配额 TOCTOU 与费用放大** | 中高 | 已登录用户并发请求 / 一次提问触发工具循环 + Master 多次 CHAT 记账 | 日配额可超发；上游成本放大 4~6 倍，无 token/成本上限 | **已证实（代码路径）** | `quotas/service.py:55-64,117-129`；`configurable.py:243-260`；`orchestrator.py:808-812` |
| 9 | **AGT-01 SEQUENTIAL 旧键不接力** | 中高 | SERVICE_GUIDE/ACADEMIC/CAMPUS_LIFE 串行计划（如办事指南 + 教务） | 前序 Agent 结果被丢弃，串行链路退化为“独立并行后拼接”，复杂办事问答质量下降 | **已证实（代码；测试探针偏差）** | `orchestrator.py:548-565`；`academic.py:39-40`；`service.py:48-49` |
| 10 | **BIZ-03 业务只写不读 / 教师作业端点缺失** | 中高 | 学生提交报修/奖学金后查询进度；教师查作业/未交 | 用户无法自助追踪业务状态、教师无法在页面管理作业，只能依赖对话工具 | **已证实（代码 + API 契约）** | `student_router.py`（6 端点）；`V1.1_API_DESIGN.md:259-261,265-268` |

**次级高风险（未入 Top 10，但上线前需评估）**：SEC-29 `ENV=dev` 默认、SEC-14 镜像 root/依赖不锁定、SEC-15 备份明文、BIZ-04 `messages` 无 tenant_id、FE-02 演示课程未标注、SEC-01/03 JWT 强度与吊销 TTL、BIZ-05 默认租户与对账跨租户写。

---

## 七、优化建议（按优先级分组）

### 7.1 上线前必做（阻断项 + 高风险的“最小闭环”）

| 序 | 对应问题 | 最小改动 | 验收标准 |
|---|---|---|---|
| 1 | RAG-01 | 生成后解析正文【资料N】，越界编号剔除或按 citations 重映射；或要求模型输出结构化 `[cite_id]` 再由服务端渲染 | 构造“正文引用【资料9】但只下发 2 条”的用例必须失败；32 题复跑越界=0 |
| 2 | RAG-02 | 拒答判定后抑制/标注 citations；阈值分层（强命中→卡片、弱命中→“可能有线索”） | 拒答答案 `citation_count=0` 或明确“参考线索”区块；回归测试 |
| 3 | BIZ-01 | 四个真实写入路径显式 `is_mock_data=False`；`_purge_demo` 仅删 `mock_data_source='SEED'` 或 demo 用户白名单 | 真实写入行 `is_mock_data=false`；`demo reset` 后真实行存活；回归测试 |
| 4 | BIZ-02 | 注册/管理员建号后自动创建 `personal_profiles`（学生无班级、教师无课程），或提供管理员建档端点 + 前端引导 | 新用户登录后 profile 200、课表/通知为空而非 404/500；验收用例 |
| 5 | SEC-04 | Caddy `header_up X-Forwarded-For {remote_host}` 覆盖；应用只信任 `TRUSTED_PROXY_IPS`；加账号+IP 双维失败计数/锁定 | 伪造 XFF 不能更换限流 key；连续失败锁定生效；部署抓包证据 |
| 6 | AGT-02 | `derive_plan` 与六 Agent 键对齐（或旧键映射到六 Agent）；启动/运行注册表覆盖度自检告警 | 仅 6 Agent 种子下 ACADEMIC/SERVICE_GUIDE 路由 `agents` 非 general；回归测试 |
| 7 | AGT-01 | 旧键 `academic/service/campus_life` 的 `build_messages` 消费 `prior_outputs`，或 `derive_plan` 直接输出六 Agent 键 | 真实旧键串行用例断言前序输出进入第二步 prompt |
| 8 | FE-01 | 前端改读 `chunk_previews`；删除 `token_count` 或后端补字段 | 文档详情切片列表非空、“共 N 个”显示；契约检查 |
| 9 | 部署基线 | 生产 compose 显式 `ENV=prod` + 启动断言；镜像非 root；依赖 lock/hash；备份 `chmod 700` + 加密；Caddy 加 CSP | 启动自检通过；`pip-audit`/`npm audit` 无高危；备份加密验证 |
| 10 | 未验证项 | 在真实模型预算授权下**复跑 32 题**（记录新 JSON）；补 Playwright 三态 E2E、浏览器实测、基础压测、真实 HTTPS | 32 题自动通过率 + 3 题人工判定有本轮证据；压测报告；HTTPS 抓包 |

### 7.2 高优先（上线后 1~2 个迭代内完成）

| 序 | 对应问题 | 最小改动 |
|---|---|---|
| 1 | AGT-03 | `/agents/{id}/test` 改为加载 DTO→`build_skill`→校验白名单/角色，可选最小 LLM 探活；测试断言失败原因枚举 |
| 2 | AGT-04/SEC-07 | 工具轮/合并改用 `CHAT_TOOL`/`CHAT_MERGE` 或在配额统计按 `conversation+message` 去重；补额度回归 |
| 3 | AGT-05 | `resolve_plan` 增 `user.role ∈ dto.allowed_roles`；管理端暴露字段；补越权测试 |
| 4 | AGT-06 | PRIVATE 判定前置到 `route_intent` 最前（SIM 白名单例外）；LLM 结果二次正则校验 |
| 5 | BIZ-04/05/06 | `messages` 增 tenant_id 或查询强制 JOIN 校验；租户来源统一 `current_user.tenant_id`；Redis 序列键加租户前缀 |
| 6 | SEC-05 | Redis 原子占位计数（INCR+EXPIRE）或 DB 行锁，失败补偿 |
| 7 | RAG-03 | `tool_results` 统一 escape + `<untrusted_tool_results>` 边界 |
| 8 | RAG-04 | 每文档限 1~2 chunk + 文档级 Map 摘要→Master Reduce |
| 9 | FE-02 | `CourseBlockOut` 增 `is_mock_data` + Badge，或标题改“演示课表” |
| 10 | BIZ-03 | 补学生报修/申请查询、奖学金预检、教师作业端点、后台派单；或正式修订 API 契约并同步验收标准 |

### 7.3 中期改进（1~2 个月内）

| 序 | 对应问题 | 改进 |
|---|---|---|
| 1 | RAG-05/06/07/08/09 | 公共 `ef_search`、归并单一实现、跨页切片/表格解析、引用 chunk/页码/深链、knowledge_agent 工具可达 |
| 2 | RAG-10/11/12/13/14/15/16 | guide 截断/作为 citation、token 预算、指南 BM25/去停用词、降级透传、公共查重、混合检索/Rerank、OCR |
| 3 | AGT-07/08/09/10/11/12 | 工具轮文本透出、删除死代码、reap 对账标记、兜底合并、工具轨迹落库、补真实整链测试 |
| 4 | BIZ-07/08/09/10/11/12 | 重置/对账审计、班级通知管控字段、内容初始化、读取审计、demo 删除边界、补跨租户/真实写入回归 |
| 5 | FE-03/04/05/06/07/08/09/10/11/12/13/14/15 | 任务创建/编辑入口、管理端档案/对账/Agent 日志入口、通知置顶、配额前端校验、OpenAPI 生成类型、SSE 重连、403 引导、强制改密、去重封装、tool_call call_id |
| 6 | SEC-01/02/03/06/08/09/10/11/13/14/15/16/18/19/20/25/27/28/29/30/31/32/33 | 密钥强度断言、HttpOnly Cookie、吊销 TTL 解耦、Redis TIME、流式落盘、magic bytes、文件名分离、prod 断言、CSP、lock/hash、备份加密、restore 确认串、探针脱敏、历史/记忆边界、查询限长、消息分页、graceful shutdown、base_url 白名单、health 拆分、请求体上限、TrustedHost |
| 7 | 工程能力 | 前端引入 Vitest + 契约快照测试；CI 增加 `pip-audit`/`npm audit`/`tsc --noEmit`/pytest；压测（k6/locust）纳入发布门禁 |

---

## 八、最终是否具备进入云端部署阶段的建议

### 8.1 明确结论

**结论：不建议当前代码直接进入“面向真实师生的云端生产部署”；可以有条件进入“受控预发布/封闭演示环境（staging）”。**

- **可以做的**：部署到云端 staging/内测域，仅对内部人员/评审开放；使用演示账号；页面与文档明确标注“模拟数据/演示环境”；用于验证 HTTPS、反向代理、容器编排、SSE 长连接与 32 题评测。
- **不可以做的**：以当前代码对真实新生/在校生开放注册并承诺“可查个人课表/成绩/办事进度、引用可核对”。原因：BIZ-02 使真实新用户个人业务全空；BIZ-01 使真实业务数据可被运维重置删除且被标为模拟；RAG-01/RAG-02 使“引用可信”承诺不成立；SEC-04 使登录防爆破在真实部署下可能失效；AGT-02 可能让核心问答静默降级。

### 8.2 前置条件清单（进入 staging 的最低条件）

1. 生产/预发布 compose 显式 `ENV=prod`（或 staging 明确环境标识），启动断言；镜像非 root；备份加密与目录权限；Caddy 至少加 CSP report-only。
2. 关闭/限制 `NET_GUARD_ALLOW_HOSTS`；`base_url` 生产域名白名单；确认 `JWT_SECRET` 长度与熵、`POSTGRES_PASSWORD` 与 DSN 一致且为强口令（不在报告中记录具体值）。
3. staging 部署后完成 XFF 抓包验证（SEC-04）与登录失败锁定策略验证。
4. 仅使用演示账号/演示数据；页面显著标注“演示/模拟”，不得把 `sim_*` 展示为官方教务数据。
5. 明确 demo reset 在 staging 的使用边界（仍建议先修 BIZ-01，避免误删演练数据）。
6. 记录并归档一次真实模型 32 题评测的**本轮** JSON（需预算授权），注明日期/基线/模型。

### 8.3 阻塞项清单（进入“真实生产上线”前必须解决）

| 类别 | 阻塞项 | 对应问题 |
|---|---|---|
| 可信交付 | 答案引用编号越界、拒答仍展示引用 | RAG-01、RAG-02 |
| 数据安全 | 真实业务被标 mock、demo reset 可删真实数据 | BIZ-01 |
| 真实可用 | 新用户无档案，个人业务全空 | BIZ-02 |
| 路由正确性 | 仅 6 Agent 种子下核心问答静默降级 general | AGT-02 |
| 认证安全 | 登录限流可伪造 XFF（需部署验证并修复） | SEC-04 |
| 昂贵/配额 | 配额 TOCTOU + 单消息多次计费，无成本上限 | SEC-05、AGT-04、SEC-07 |
| 串行质量 | 旧键 SEQUENTIAL 不接力 | AGT-01 |
| 展示正确 | 知识库切片预览失效 | FE-01 |
| 未验证门禁 | 32 题本轮未跑、无压测、无真实 HTTPS/浏览器实测、无 CVE 扫描 | E 类全部 |

> 上述 9 组中，前 6 组属于“**不修复不得生产**”；后 3 组属于“**未取得证据不得宣称通过**”。修复后可进入“生产候选（RC）”复审，复审通过再放量。

---

## 附录

### 附录 A：证据索引（本轮 7 份证据文件与关键命令）

| # | 文件 | 内容要点 | 取证方式 |
|---|---|---|---|
| 1 | `evidence/12-cross-audit/01-runtime-evidence.md` | 261 passed/0 failed/exit 0；前端 build exit 0/tsc 0 错误；health；迁移 0005；36 READY/713 chunks；3 条模型配置；32 题 dry-run 与历史 JSON 核对 | 【运行证据】pytest、npm build、curl、psql、脚本 dry-run |
| 2 | `evidence/12-cross-audit/02-rag-knowledge.md` | 入库/检索链路真实；RAG-01/02/03/04/05/06/07/08 等；引用越界 15/32；拒答引用 5 题；跨文档 50~60% | 【代码证据】+【运行证据（历史）】 |
| 3 | `evidence/12-cross-audit/03-agent-tooling.md` | Function Calling/ToolRuntime/确认执行器/状态机真实；AGT-01/02/03/04/05/06/09 等；测试真实性核查 | 【代码证据】静态 |
| 4 | `evidence/12-cross-audit/04-business-isolation.md` | 业务链路完整度（学生 75%/教师 70%/真实账号 20%）；RBAC/越权矩阵；tenant 35/37；BIZ-01/02/03/04/05/06/07 | 【代码证据】+【运行证据】只读 SQL |
| 5 | `evidence/12-cross-audit/05-frontend-consistency.md` | 110/110 契约命中；101/110 字段一致；25 页 24 真实；FE-01~17 | 【代码证据】静态 |
| 6 | `evidence/12-cross-audit/06-security-performance.md` | 认证/SSRF/注入/上传/限流/性能/部署；SEC-01~33；Top5 风险 | 【代码证据】+ 本地语义验证 |
| 7 | `evidence/12-cross-audit/07-second-round-cross-audit.md`（本文件） | 汇总与裁决：验证表、问题总表、核心能力、Top10、建议、部署结论 | 综合 T1~T6 + 本轮抽查 |

**关键命令（原样，便于复现）**

```bash
# 基线
git rev-parse HEAD
git status --short
git log --oneline -5

# 后端全量测试（容器内，测试库 + Redis db15）
docker exec -e TEST_DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@postgres:5432/campusmind_test \
  -e TEST_REDIS_URL=redis://redis:6379/15 \
  campusmind-api python -m pytest -q --tb=short

# 前端构建
cd frontend && npm run build

# 健康检查
curl -s -m 10 http://localhost:8000/api/v1/health

# 迁移与表
docker exec campusmind-postgres psql -U campusmind -d campusmind \
  -c "SELECT version_num FROM alembic_version;" -c "\dt"

# 知识库状态（只读）
docker exec campusmind-postgres psql -U campusmind -d campusmind \
  -c "SELECT count(*) docs, count(*) FILTER (WHERE processing_status='READY') ready FROM knowledge_documents;" \
  -c "SELECT count(*) FROM knowledge_chunks;"

# 32 题 dry-run（不发起网络）
python scripts/eval_32_questions.py --dry-run
```

### 附录 B：未验证 / 阻塞项清单（不得当作已通过）

| # | 未验证/阻塞项 | 原因 | 需要的证据 |
|---|---|---|---|
| 1 | 32 题真实模型评测（本轮） | 硬性约束禁止产生不可控模型费用，未获预算授权；仅 dry-run | 本轮日期/基线/模型/JSON + 3 题人工判定记录 |
| 2 | 真实外部模型/Embedding 端到端质量 | 未主动调用；仅从 `ai_usage_logs` 推断近期可用 | 真实问答样本与人工评分 |
| 3 | 异构 Backup Key 容灾（Q32） | 未验证备用是否与主模型异构 | 配置与切换实测流水 |
| 4 | Playwright 三态 E2E、`h06_expired_check.py`、`dynamic_control_check.py`、`e2e_up/down.ps1` | 本轮未执行 | 运行日志与截图 |
| 5 | 前端浏览器实测/响应式/移动端 | 仅 build 通过 | 多分辨率截图/交互录像 |
| 6 | 前端自动化单元测试 | 项目不存在 Vitest/Jest | 新增测试与 CI 结果 |
| 7 | 并发/压测（连接池、SSE 长连接、25 路假设） | 无压测 | k6/locust 报告与连接池指标 |
| 8 | 真实 HTTPS 握手/域名部署 | staging 未启动 | 抓包/证书/浏览器验证 |
| 9 | HNSW 是否命中、tenant 预过滤代价 | 未做 EXPLAIN | `EXPLAIN (ANALYZE)` 计划 |
| 10 | 依赖 CVE/锁版本审计 | 未联网（pip-audit/npm audit/OSV） | 扫描报告 |
| 11 | demo reset 真实删除范围实测 | 未在真实数据上执行（禁止写操作） | 隔离环境演练 + 前后计数 |
| 12 | 跨租户越权用例（tickets/chat/personal/messages） | 测试盲区；仅 usage stats 有第二租户用例 | 第二租户构造 + 404/403 断言 |
| 13 | 真实写入 `is_mock_data=false` 回归 | 现有测试未断言；BIZ-01 未被测试发现 | 新增回归用例 |
| 14 | SEC-04 Caddy XFF 实际行为 | 需部署抓包 | 反代配置与请求头证据 |
| 15 | 真实业务“学生提交报修/奖学金后查询” | 端点缺失（BIZ-03），无法验证 | 补齐端点后的 E2E |

### 附录 C：报告使用限制

- 本报告所有“已证实”仅指“代码/配置行为已核实”或“历史运行产物明确记录”，**不等价于生产验证通过**。
- “理论可行/待验证”项不得作为生产通过依据；未验证项不得在对外材料中写成“已通过”。
- 报告中未记录任何真实 API Key、密码、Token 或完整个人邮箱；涉及账号一律脱敏。
- 本报告仅为审计结论与建议，不构成对项目商业价值、团队能力或交付工期的评价。

---

**（报告完）**