# CampusMind 现有数据库审计报告 (`DATABASE_AUDIT.md`)

- **审计对象**：`backend/alembic/versions/0001_initial_schema.py`（16 表）、`0002_agent_registry_and_run_logs.py`（2 表）、`backend/app/models/__init__.py` 及全部模块 `models.py`
- **数据库引擎**：PostgreSQL 16 + `pgvector` + `pgcrypto`
- **审计口径（R2 复核后修订）**：`tenant_id` 覆盖口径为 **16/18**——例外为 `tenants`（租户根表，无 `tenant_id`）与 `messages`（无 `tenant_id`，仅经 `conversation_id` 间接归属，属真实隔离弱点）；表数口径见「一·补、表数口径基线」。
- **证据纪律（对齐 `V1.1_BLOCKER_RESOLUTION_MATRIX.md` G-20）**：文中「已实现 / 已使用 / 不存在」类判断均附 `文件:行号` 依据；无代码证据支撑的判断一律标注「**待验证**」并说明待验证点。
- **修订批次**：第二轮整改 T11；依据 `review/R2_contract_db_facts.md`（T2-02、T2-13 及夸大/漏报汇总）、`V1.1_BLOCKER_RESOLUTION_MATRIX.md`（G-01、G-20）。

---

## 一、现有 18 张表全量盘点与使用状态核查（16/18 含 `tenant_id`）

| # | 表名 | 所属模块 | 关键字段与约束 | 级联 / 隔离特征 | 实际使用状态 |
|---|---|---|---|---|---|
| 1 | `tenants` | `tenants` | `id`, `code` (uq), `name`, `welcome_*`, `ticket_disclaimer`, `suggested_questions` (JSONB) | **租户根表，不含 `tenant_id` 列**（`tenants/models.py:14-36`；`0001:31-46`），以 `id` 作为全部业务表的租户锚点 | **已使用**（当前仅单校种子 `ynufe`） |
| 2 | `users` | `users` | `id`, `tenant_id`, `email` (uq per tenant), `campus_id_no`, `display_name`, `department`, `password_hash`, `role` (`STUDENT`/`TEACHER`/`ADMIN`), `status`, `must_change_password` | `tenant_id` 外键隔离 | **已使用**（缺失学生/教师精细档案字段） |
| 3 | `role_applications` | `users` | `id`, `tenant_id`, `user_id`, `requested_role`, `staff_no`, `department`, `reason`, `status`, `reviewer_id`, `review_comment`, `reviewed_at`（`users/models.py:66-67`；`0001:79-80`） | FK `tenants`, `users` | **建表未使用**（无任何 API/Service/UI） |
| 4 | `conversations` | `chat` | `id`, `tenant_id`, `user_id`, `title`, `message_count`, `last_message_at` | 用户级强隔离（按 `user_id` 查询） | **已使用** |
| 5 | `messages` | `chat` | `id`, `conversation_id`, `role`, `content`, `intent_type`, `citations` (JSONB), `model_name`, `is_fallback`, `prompt/completion_tokens` | `ON DELETE CASCADE` 随会话删除；**不含 `tenant_id` 列**（`chat/models.py:40-60`；`0001:105-122`），仅经 `conversation_id` → `conversations.tenant_id` 间接归属——**真实隔离弱点** | **已使用** |
| 6 | `knowledge_categories` | `knowledge` | `id`, `tenant_id`, `name`, `code` (uq per tenant), `sort_order` | 租户级公共分类 | **已使用**（`init-system` 仅种子 4 类，见 `cli.py:36-41`；扩到 7 类须另跑 `scripts/seed_categories_guides.py:33-37` 建库，`scripts/ingest_campus_data.py:60-68` 为 7 类编码集合） |
| 7 | `knowledge_documents` | `knowledge` | `id`, `tenant_id`, `category_id` (SET NULL), `title`, `file_*`, `file_hash_sha256`, `storage_path`, `source_url`, `publisher`, `expires_at`, `processing_status`, `effective_status`, `uploaded_by` | **仅租户级公共隔离**；`uploaded_by` 仅作操作人记录，非私有归属 | **已使用**（仅管理员可写） |
| 8 | `knowledge_chunks` | `knowledge` | `id`, `tenant_id`, `document_id` (CASCADE), `chunk_index`, `content`, `token_count`, `page_number`, `metadata` (JSONB), `embedding` (`Vector(1024)`) | 建有 HNSW 余弦索引；`tenant_id` 冗余列加速预过滤 | **已使用**（`metadata` 字段当前为空 `{}`，未利用） |
| 9 | `notices` | `notices` | `id`, `tenant_id`, `title`, `content`, `category`, `status` (`PUBLISHED`/`OFFLINE`), `is_pinned`, `expires_at`, `author_id`, `updated_by` | 全校公告，无定向班级/受众范围字段 | **已使用** |
| 10 | `faqs` | `guides` | `id`, `tenant_id`, `category`, `question`, `answer`, `sort_order`, `status`, `created_by` | 租户级公共 FAQ | **已使用** |
| 11 | `service_guides` | `guides` | `id`, `tenant_id`, `title`, `category`, `department`, `target_roles`, `summary`, `process_content`, `external_link`, `status` | 租户级公共办事指南 | **已使用** |
| 12 | `service_requests` | `tickets` | `id`, `tenant_id`, `request_no` (uq `SR-YYYYMMDD-NNNN`), `requester_id`, `category`, `title`, `description`, `status`, `assignee_id`, `resolution_note` | 提交人/被指派人/ADMIN 隔离 | **已使用**（人工处理通用工单） |
| 13 | `ai_model_configs` | `ai_gateway` | `id`, `tenant_id`, `model_type` (`CHAT`/`EMBEDDING`), `base_url`, `model_name`, `encrypted_api_key`, `priority_role` (`PRIMARY`/`BACKUP`/`DISABLED`) | 部分唯一索引 `uq_ai_models_active_role` 保证主/备唯一 | **已使用** |
| 14 | `quota_policies` | `quotas` | `id`, `tenant_id`, `role` (uq per tenant), `daily_request_limit`, `rate_limit_per_minute`, `max_input_chars` | 按租户+角色配额 | **已使用**（`max_input_chars` 列未实际接入请求校验） |
| 15 | `ai_usage_logs` | `ai_gateway` | `id`, `tenant_id`, `user_id`, `conversation_id` (SET NULL), `usage_date`, `usage_type`, `provider`, `model_name`, `is_fallback`, `status`, `error_code`, `latency_ms`, `*_tokens`, `estimated_cost` | 不含对话正文 | **已使用** |
| 16 | `audit_logs` | `audit` | `id`, `tenant_id`, `actor_id`, `action`, `target_type`, `target_id`, `detail` (JSONB), `ip_address` | 租户内管理员可见 | **已使用** |
| 17 | `agent_registry` | `chat.agent_models` | `id`, `tenant_id`, `agent_key` (uq per tenant), `display_name`, `duty_prompt`, `supported_intents` (JSONB), `tool_whitelist` (JSONB), `model_type`, `enabled`, `sort_order` | 租户内 Agent 注册表 | **部分使用**（`duty_prompt`/`tool_whitelist`/`model_type` 运行时未消费） |
| 18 | `agent_run_logs` | `chat.agent_models` | `id`, `tenant_id`, `task_id`, `conversation_id` (SET NULL), `message_id` (SET NULL), `user_id` (SET NULL), `route_decision`, `agents_involved` (JSONB), `execution_mode`, `duration_ms`, `status`, `result_summary`, `error_code` | 执行轨迹摘要日志 | **部分使用**（`task_id` 悬空无主表；`message_id` 恒写 `None`） |

**表清单口径说明（16/18）**

- 18 张表中 **16 张**含 `tenant_id` 列（含外键约束）；**例外 2 张**：
  - `tenants`：租户根表，以自身 `id` 为租户锚点，无 `tenant_id`（自引用无意义）。
  - `messages`：无 `tenant_id`，仅经 `conversation_id` 间接归属到 `conversations.tenant_id`（`chat/models.py:40-41`、`0001:118-121`）。
- `messages` 缺直接租户列属**真实隔离弱点**：跨租户越权只能依赖会话关联校验，缺少数据库层租户兜底；V1.1 新增业务表必须显式带 `tenant_id`，不得沿用此间接归属模式。该弱点在生产流量下的可利用性未实测——**待验证**（需构造跨租户 `conversation_id` 访问用例，本轮未运行数据库）。

---

## 一·补、表数口径基线（现有 18 → V1.1 新增 19 → 合计 37）

| 口径项 | 数量 | 构成与依据 |
|---|---|---|
| 现有表（V1.0 冻结） | **18** | `0001_initial_schema.py` 建 16 表 + `0002_agent_registry_and_run_logs.py` 建 2 表（`models/__init__.py:3,7-21` 注册 18 个模型类） |
| V1.1 新增 | **19** | Personal 核心 7（`personal_profiles`、`personal_preferences`、`personal_memories`、`personal_documents`、`personal_knowledge_chunks`、`personal_tasks`、`personal_schedules`）+ Agent 执行明细 1（`agent_execution_records`）+ 模拟校园业务 11（`sim_classes`、`sim_courses`、`sim_course_enrollments`、`sim_exams`、`sim_grades`、`business_assignments`、`business_assignment_submissions`、`business_repair_orders`、`business_notifications`、`business_notification_recipients`、`business_applications`） |
| V1.1 完成后合计 | **37** | 18 + 19 = 37 |

- 本表为**唯一表数口径**，与 `V1.1_BLOCKER_RESOLUTION_MATRIX.md` G-01 一致；本文其他小节（含第三节演进策略总表）出现 8/9/10/16/18/36 等数字均以此表为准修正。
- 迁移落地路径：`0003_v11_personal_and_agents.py`（7+1 表）+ `0004_v11_campus_sim_business.py`（11 表），详见矩阵 S-01。
- **待验证**：37 张表的实际建成数量需在独立测试库执行 `alembic upgrade head` 后以 `alembic_version` + 结构快照核对（本轮为只读文档审计，未运行迁移）。

---

## 二、核心架构维度审计结论

### 1. 是否支持用户级数据隔离？
**结论：仅对话与工单支持，知识与业务数据完全不支持。**
- `conversations` / `messages` 通过 `Conversation.user_id` 隔离；`service_requests` 通过 `requester_id` / `assignee_id` 隔离；`ai_usage_logs` 按 `user_id` 统计配额（`quotas/service.py:106-112`）。
- 需注意：`messages` **自身不含 `tenant_id`**，其租户归属完全由 `conversation_id` → `conversations` 推导（`chat/models.py:40-41`），数据库层无租户兜底，属真实隔离弱点（见 §一 表清单口径说明）。
- `knowledge_documents` 与 `knowledge_chunks` **不存在 `owner_id` 或归属作用域字段**，检索 SQL 仅按 `tenant_id` 过滤。目前没有任何个人文档、个人偏好、个人记忆、个人任务或个人日程的存储表。

### 2. 是否支持一个用户拥有多个个人文档？
**结论：不支持。**
- 现有的 `knowledge_documents` 语义上属于学校公共知识库（`category_id` 关联校级分类，`effective_status` / `uploaded_by` 面向管理员运维），且后端禁止学生与教师上传、查询或删除知识库文档（`knowledge/admin_router.py:32-35`，路由级 `require_roles("ADMIN")`）；前端各页面准入是否全覆盖未逐页实测——**待验证**。

### 3. 是否支持不同角色的业务数据？
**结论：不支持。**
- `users` 表仅有 `role` 枚举与通用字段 `campus_id_no`、`department`。
- 数据库中**没有任何学生专属业务表**（如专业/年级/班级/宿舍信息、课程表、考试安排、成绩、宿舍报修工单、奖学金申请），也**没有任何教师专属业务表**（如职称、授课课程、班级花名册、作业定义与提交状态、班级定向通知）。

### 4. 是否能够区分公共数据和个人私有数据？
**结论：不能。**
- 现有所有知识数据（`knowledge_documents`/`knowledge_chunks`、`notices`、`faqs`、`service_guides`）全部默认为全租户共享的公共数据，没有任何 `knowledge_scope`（如 `PUBLIC` / `PERSONAL`）或 `visibility` 字段。

### 5. 是否支持后续多学校扩展？
**结论：数据库结构层面支持度良好，但应用层尚未完全放开。**
- **优点**：18 张表中有 **16 张**内置 `tenant_id` 列及外键约束；唯一索引（如 `uq_users_tenant_email`、`uq_kb_categories_tenant_code`、`uq_agent_registry_tenant_key`）均以 `(tenant_id, ...)` 复合定义；`knowledge_chunks` 也冗余了 `tenant_id` 以加速预过滤。
- **例外（不得表述为"全部表"）**：`tenants` 为租户根表，无 `tenant_id`（`tenants/models.py:14-36`）；`messages` 无 `tenant_id`，仅经 `conversation_id` 间接归属（`chat/models.py:40-41`），属真实隔离弱点。
- **缺口**：`get_current_tenant`（`deps.py:60-70`）固定按 `settings.DEFAULT_TENANT_CODE`（`ynufe`）加载默认租户；`service_requests.request_no` 的唯一索引 `uq_service_requests_no` 未带 `tenant_id`（`tickets/models.py:15`，全局唯一但尚可接受）；缺少跨校平台超管（`SUPER_ADMIN`）或租户选择入口。

### 6. 是否存在重复或不合理的数据结构？
经核查发现以下 5 处结构性隐患：
1. **`users` 表承担过多角色档案职责**：`campus_id_no` 和 `department` 对学生代表学号/学院，对教师代表工号/学院，但无法表达学生年级/专业/班级/宿舍及教师职称/研究方向/授课门类。V1.1 应建立独立的 `personal_profiles`（扩展档案），而非把数十个空值列堆进 `users` 主表。
2. **`agent_registry` 存在“僵尸配置列”**：`duty_prompt`、`tool_whitelist`、`model_type` 已建列并在管理后台提供完整编辑 UI，但后端调度代码从未消费。
3. **`agent_run_logs` 的关联外键断裂**：`task_id` 没有对应的 `tasks` 主表；`message_id` 永远写入 `NULL`（因为在流式结束后写日志时还未插入或回填 `assistant_message.id`）。
4. **`service_requests` vs 结构化业务工单**：`service_requests` 仅支持自由文本投诉/咨询工单（`title`/`description`），缺乏宿舍楼栋/房间/故障分类/资产/关联任务等结构化字段，不宜直接硬塞模拟宿舍报修全部字段。
5. **`notices` vs 定向班级通知**：`notices` 是全校广播公告，无 `target_class_id` / `recipient_ids` 字段。

### 7. 审计日志的客户端 IP 采集是否统一？
**结论：未完全统一——`knowledge`、`ai_gateway` 两处 admin_router 未复用共享函数，其余 5 个模块已复用；不得据此推断"全仓 IP 采集失效"。**
- 共享函数 `get_client_ip`（`common/deps.py:28-38`，优先 `X-Forwarded-For` 首跳 / `X-Real-IP`）。
- **未复用（2 处，直接取 `request.client.host`）**：`knowledge/admin_router.py:43-44`（`_client_ip`，调用点 `:81,102,122,193,237,258,275,295`）、`ai_gateway/admin_router.py:21-22`（`_client_ip`，调用点 `:50,74,96`）。反代/容器部署下这 2 处的 `audit_logs.ip_address` 会记成内网地址。
- **已复用（5 个模块）**：`auth`（`router.py:29-30`、`:46,73`）、`users`（`admin_router.py:36-37` 及 `:96,120,146,169`）、`notices`（`router.py:69,91,108`）、`guides`（`admin_router.py:67,82,96,131,146,160`）、`tickets`（`router.py:138`、`admin_router.py:81`，经 `tickets/service.py:15` 转出共享函数）；另有 `chat/agents/admin_agents_router.py:101` 亦已复用。
- **待验证**：反代场景下上述 2 处实际写入的 IP 值（需在反向代理后构造一次管理端写操作并查 `audit_logs.ip_address`，本轮未运行服务）。

---

## 三、V1.1 数据库演进策略总表（复用 / 扩展 / 新增）

| 分类 | 表名 | V1.1 处置策略与理由 |
|---|---|---|
| **直接复用（不修改或仅逻辑复用）** | `tenants` | 复用作为学校/租户主表（多校扩展基石） |
| | `users` | 复用作为统一登录账号、认证凭证、角色（`STUDENT`/`TEACHER`/`ADMIN`）与状态管控主表 |
| | `conversations`、`messages` | 复用作为会话记忆基础表，支撑所有 Agent 对话与消息持久化 |
| | `knowledge_categories`、`knowledge_documents`、`knowledge_chunks` | **保留纯公共校园知识库职责不变**（确保公共 RAG 0 回归风险与管理员操作兼容） |
| | `faqs`、`service_guides`、`notices` | 复用作为校园公共服务内容源（其中 `notices` 保持全校公告语义；`faqs`/`notices` 可暴露给 Knowledge/Public 工具查询） |
| | `service_requests` | 保留用于自由咨询工单；宿舍报修等结构化模拟业务独立建表（可选同步或关联） |
| | `ai_model_configs`、`quota_policies`、`ai_usage_logs`、`audit_logs` | 直接复用统一大模型网关、配额限流与安全审计体系 |
| **需要扩展（增量改字段/用起来）** | `agent_registry` | 扩展写入 V1.1 新 Agent 种子；新增可选字段 `allowed_roles`（JSONB，控制哪些角色可调用该 Agent，默认全部）；**真正激活** `duty_prompt`、`tool_whitelist`、`model_type` |
| | `agent_run_logs` | 保留总体任务轨迹摘要；修复 `message_id` 回填；增加可选关联 `personal_task_id`（指向 `personal_tasks.id`），或与细粒度 `agent_execution_records` 关联 |
| | `role_applications` | 现有建表未用，V1.1 可在 P1/P2 按需开放教师角色申请工作流 |
| **需要新增（Personal + Agent 执行 + 模拟业务）** | **Personal 核心 (7 表)** | `personal_profiles`、`personal_preferences`、`personal_memories`、`personal_documents`、`personal_knowledge_chunks`、`personal_tasks`、`personal_schedules` |
| | **Agent 执行明细 (1 表)** | `agent_execution_records`（记录每次任务下的多步/多工具调用参数摘要、授权结果、状态与验证结果） |
| | **模拟校园业务 (11 表)** | 教务基础与学生数据：`sim_classes`、`sim_courses`、`sim_course_enrollments`、`sim_exams`、`sim_grades`；业务办理与教师教学：`business_assignments`、`business_assignment_submissions`、`business_repair_orders`、`business_notifications`、`business_notification_recipients`（学生通知收件明细，见矩阵 S-05）、`business_applications` |

- **新增合计 19 张**（Personal 7 + Agent 执行 1 + 模拟校园业务 11），完成后全库 **37 张**，与「一·补、表数口径基线」及矩阵 G-01 一致。
- V1.1 新增表一律显式带 `tenant_id`（对齐 G-20）；`business_notification_recipients` 等关联明细表亦不例外，不得沿用 `messages` 的间接归属模式。
- **待验证**：各表字段终稿以 `V1.1_DATABASE_DESIGN.md` 为准，与本总表的表名/数量一致性需在阶段 0 文档定稿时复核；本轮未运行迁移。
