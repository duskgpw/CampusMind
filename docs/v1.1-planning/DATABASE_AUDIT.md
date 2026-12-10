# CampusMind 现有数据库审计报告 (`DATABASE_AUDIT.md`)

- **审计对象**：`backend/alembic/versions/0001_initial_schema.py`（16 表）、`0002_agent_registry_and_run_logs.py`（2 表）、`backend/app/models/__init__.py` 及全部模块 `models.py`
- **数据库引擎**：PostgreSQL 16 + `pgvector` + `pgcrypto`

---

## 一、现有 18 张表全量盘点与使用状态核查

| # | 表名 | 所属模块 | 关键字段与约束 | 级联 / 隔离特征 | 实际使用状态 |
|---|---|---|---|---|---|
| 1 | `tenants` | `tenants` | `id`, `code` (uq), `name`, `welcome_*`, `ticket_disclaimer`, `suggested_questions` (JSONB) | 全部业务表的租户根实体 | **已使用**（当前仅单校种子 `ynufe`） |
| 2 | `users` | `users` | `id`, `tenant_id`, `email` (uq per tenant), `campus_id_no`, `display_name`, `department`, `password_hash`, `role` (`STUDENT`/`TEACHER`/`ADMIN`), `status`, `must_change_password` | `tenant_id` 外键隔离 | **已使用**（缺失学生/教师精细档案字段） |
| 3 | `role_applications` | `users` | `id`, `tenant_id`, `user_id`, `requested_role`, `staff_no`, `department`, `reason`, `status`, `reviewer_id` | FK `tenants`, `users` | **建表未使用**（无任何 API/Service/UI） |
| 4 | `conversations` | `chat` | `id`, `tenant_id`, `user_id`, `title`, `message_count`, `last_message_at` | 用户级强隔离（按 `user_id` 查询） | **已使用** |
| 5 | `messages` | `chat` | `id`, `conversation_id`, `role`, `content`, `intent_type`, `citations` (JSONB), `model_name`, `is_fallback`, `prompt/completion_tokens` | `ON DELETE CASCADE` 随会话删除 | **已使用** |
| 6 | `knowledge_categories` | `knowledge` | `id`, `tenant_id`, `name`, `code` (uq per tenant), `sort_order` | 租户级公共分类 | **已使用**（种子 4 类 + 入库工具扩至 7 类） |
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

---

## 二、核心架构维度审计结论

### 1. 是否支持用户级数据隔离？
**结论：仅对话与工单支持，知识与业务数据完全不支持。**
- `conversations` / `messages` 通过 `Conversation.user_id` 隔离；`service_requests` 通过 `requester_id` / `assignee_id` 隔离；`ai_usage_logs` 按 `user_id` 统计配额。
- `knowledge_documents` 与 `knowledge_chunks` **不存在 `owner_id` 或归属作用域字段**，检索 SQL 仅按 `tenant_id` 过滤。目前没有任何个人文档、个人偏好、个人记忆、个人任务或个人日程的存储表。

### 2. 是否支持一个用户拥有多个个人文档？
**结论：不支持。**
- 现有的 `knowledge_documents` 语义上属于学校公共知识库（`category_id` 关联校级分类，`effective_status` / `uploaded_by` 面向管理员运维），且前端和后端均禁止学生与教师上传、查询或删除知识库文档。

### 3. 是否支持不同角色的业务数据？
**结论：不支持。**
- `users` 表仅有 `role` 枚举与通用字段 `campus_id_no`、`department`。
- 数据库中**没有任何学生专属业务表**（如专业/年级/班级/宿舍信息、课程表、考试安排、成绩、宿舍报修工单、奖学金申请），也**没有任何教师专属业务表**（如职称、授课课程、班级花名册、作业定义与提交状态、班级定向通知）。

### 4. 是否能够区分公共数据和个人私有数据？
**结论：不能。**
- 现有所有知识数据（`knowledge_documents`/`knowledge_chunks`、`notices`、`faqs`、`service_guides`）全部默认为全租户共享的公共数据，没有任何 `knowledge_scope`（如 `PUBLIC` / `PERSONAL`）或 `visibility` 字段。

### 5. 是否支持后续多学校扩展？
**结论：数据库结构层面支持度良好，但应用层尚未完全放开。**
- **优点**：全部 18 张表均内置了 `tenant_id` 列及外键约束，唯一索引（如 `uq_users_tenant_email`、`uq_kb_categories_tenant_code`、`uq_agent_registry_tenant_key`）均以 `(tenant_id, ...)` 复合定义；`knowledge_chunks` 也冗余了 `tenant_id` 以加速预过滤。
- **缺口**：`get_current_tenant`（`deps.py:60-70`）固定按 `settings.DEFAULT_TENANT_CODE`（`ynufe`）加载默认租户；`service_requests.request_no` 的唯一索引 `uq_service_requests_no` 未带 `tenant_id`（全局唯一但尚可接受）；缺少跨校平台超管（`SUPER_ADMIN`）或租户选择入口。

### 6. 是否存在重复或不合理的数据结构？
经核查发现以下 5 处结构性隐患：
1. **`users` 表承担过多角色档案职责**：`campus_id_no` 和 `department` 对学生代表学号/学院，对教师代表工号/学院，但无法表达学生年级/专业/班级/宿舍及教师职称/研究方向/授课门类。V1.1 应建立独立的 `personal_profiles`（扩展档案），而非把数十个空值列堆进 `users` 主表。
2. **`agent_registry` 存在“僵尸配置列”**：`duty_prompt`、`tool_whitelist`、`model_type` 已建列并在管理后台提供完整编辑 UI，但后端调度代码从未消费。
3. **`agent_run_logs` 的关联外键断裂**：`task_id` 没有对应的 `tasks` 主表；`message_id` 永远写入 `NULL`（因为在流式结束后写日志时还未插入或回填 `assistant_message.id`）。
4. **`service_requests` vs 结构化业务工单**：`service_requests` 仅支持自由文本投诉/咨询工单（`title`/`description`），缺乏宿舍楼栋/房间/故障分类/资产/关联任务等结构化字段，不宜直接硬塞模拟宿舍报修全部字段。
5. **`notices` vs 定向班级通知**：`notices` 是全校广播公告，无 `target_class_id` / `recipient_ids` 字段。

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
| | **模拟校园业务 (9 表)** | 教务基础与学生数据：`sim_classes`、`sim_courses`、`sim_course_enrollments`、`sim_exams`、`sim_grades`；业务办理与教师教学：`business_assignments`、`business_assignment_submissions`、`business_repair_orders`、`business_notifications`、`business_applications`（详见 `V1.1_DATABASE_DESIGN.md` 对重叠实体合并精简后的最终表清单） |
