# CampusMind 数据库设计文档（DATABASE_DESIGN.md）

- **文档版本**：V1.0
- **数据库引擎**：PostgreSQL 16 + `vector` (`pgvector`) 扩展
- **ORM 与迁移工具**：SQLAlchemy 2.0 (Async) + Alembic
- **字符集与时区**：UTF-8；所有时间字段统一采用带时区时间戳 `TIMESTAMPTZ`（应用层业务日统计基准为 `Asia/Shanghai`）

---

## 一、核心设计规范

1. **主键规范**：所有表统一采用 `UUID` 作为主键（推荐后端生成 `UUIDv4` 或时间有序 `UUIDv7`），防止前端通过自增整数 ID 遍历嗅探他人会话或服务请求数据（防 IDOR 越权枚举）。
2. **多高校扩展预埋（`tenant_id`）**：除全局系统迁移表外，所有核心业务表均包含 `tenant_id UUID NOT NULL REFERENCES tenants(id)`。MVP 阶段默认初始化单租户 `code = 'ynufe'`（云南财经大学），所有查询强制携带 `tenant_id` 过滤条件。
3. **软硬删除边界**：
   - 用户主动删除本人对话（`conversations`）时，级联物理删除对应的 `conversations` 与 `messages` 记录，确保用户隐私彻底清除（不影响已脱敏汇总的 `ai_usage_logs` 用量统计，因 `ai_usage_logs.conversation_id` 设为 `ON DELETE SET NULL`）。
   - 知识库文档删除时，级联删除 `knowledge_chunks` 中的向量切片并清理磁盘原文件。
   - 用户账号禁止物理删除（避免关联的通知、服务请求审计断链），统一通过 `status = 'DISABLED'` 停用。
4. **必需数据库扩展**：Alembic 首个迁移脚本必须执行：
   ```sql
   CREATE EXTENSION IF NOT EXISTS "pgcrypto";
   CREATE EXTENSION IF NOT EXISTS "vector";
   ```

---

## 二、核心实体关系图（ER Diagram）

```mermaid
erDiagram
    TENANTS ||--o{ USERS : "归属"
    TENANTS ||--o{ KNOWLEDGE_CATEGORIES : "拥有"
    TENANTS ||--o{ KNOWLEDGE_DOCUMENTS : "拥有"
    TENANTS ||--o{ NOTICES : "拥有"
    TENANTS ||--o{ FAQS : "拥有"
    TENANTS ||--o{ SERVICE_GUIDES : "拥有"
    TENANTS ||--o{ SERVICE_REQUESTS : "拥有"
    TENANTS ||--o{ AI_MODEL_CONFIGS : "配置"
    TENANTS ||--o{ QUOTA_POLICIES : "配置"

    USERS ||--o{ ROLE_APPLICATIONS : "提交/审核"
    USERS ||--o{ CONVERSATIONS : "拥有私人会话"
    CONVERSATIONS ||--o{ MESSAGES : "包含消息"
    USERS ||--o{ AI_USAGE_LOGS : "产生调用记账"

    KNOWLEDGE_CATEGORIES ||--o{ KNOWLEDGE_DOCUMENTS : "分类"
    KNOWLEDGE_DOCUMENTS ||--o{ KNOWLEDGE_CHUNKS : "切分向量块"

    USERS ||--o{ NOTICES : "发布"
    USERS ||--o{ SERVICE_REQUESTS : "提交(requester) / 处理(assignee)"
    USERS ||--o{ AUDIT_LOGS : "管理操作审计"
```

---

## 三、数据表详细结构定义（共 16 张核心表）

### 3.1 `tenants`（高校/租户配置表）
用于消除学校名称与文案硬编码，支撑多高校平滑演进。

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 租户唯一 ID |
| `code` | `VARCHAR(32)` | 是 | - | 唯一学校简码（MVP 初始化为 `'ynufe'`） |
| `name` | `VARCHAR(128)` | 是 | - | 学校名称（初始化为 `'云南财经大学'`） |
| `short_name` | `VARCHAR(64)` | 否 | `NULL` | 简称（如 `'云财'`） |
| `welcome_title` | `VARCHAR(255)` | 是 | `'欢迎使用智能校园助手'` | 首页/对话欢迎主标题 |
| `welcome_message` | `TEXT` | 否 | `NULL` | 首页引导副标题文案 |
| `ticket_disclaimer` | `TEXT` | 是 | 见说明 | 服务请求法定免责声明文案（默认提示不代表学校正式受理） |
| `suggested_questions` | `JSONB` | 是 | `'[]'` | 首页推荐常见问题字符串数组 |
| `is_active` | `BOOLEAN` | 是 | `true` | 是否启用 |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 创建时间 |
| `updated_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 更新时间 |

- **唯一索引**：`uq_tenants_code (code)`

---

### 3.2 `users`（用户账号表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 用户唯一 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 `tenants.id` |
| `email` | `VARCHAR(255)` | 是 | - | 登录邮箱（统一转小写存储） |
| `campus_id_no` | `VARCHAR(64)` | 否 | `NULL` | 学号或教职工号（选填，申请教师时必填） |
| `display_name` | `VARCHAR(64)` | 是 | - | 姓名或昵称 |
| `department` | `VARCHAR(128)` | 否 | `NULL` | 所属学院/部门 |
| `password_hash` | `VARCHAR(255)` | 是 | - | `Argon2id` 哈希密文 |
| `role` | `VARCHAR(20)` | 是 | `'STUDENT'` | 枚举：`STUDENT` / `TEACHER` / `ADMIN` |
| `status` | `VARCHAR(20)` | 是 | `'ACTIVE'` | 枚举：`ACTIVE` / `DISABLED` |
| `must_change_password` | `BOOLEAN` | 是 | `false` | 管理员重置密码后提示用户改密标记 |
| `last_login_at` | `TIMESTAMPTZ` | 否 | `NULL` | 最近登录时间 |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 注册时间 |
| `updated_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 更新时间 |

- **索引与约束**：
  - `uq_users_tenant_email (tenant_id, email)`（同一高校内邮箱唯一）
  - `idx_users_tenant_role_status (tenant_id, role, status)`

---

### 3.3 `role_applications`（教师身份认证申请表 — P0 建表就绪，P1 开放交互）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 申请单 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `user_id` | `UUID` | 是 | FK | 申请人 `users.id` |
| `requested_role` | `VARCHAR(20)` | 是 | `'TEACHER'` | 目标角色（固定为 `TEACHER`） |
| `staff_no` | `VARCHAR(64)` | 是 | - | 教职工工号 |
| `department` | `VARCHAR(128)` | 是 | - | 所属院系/教研室 |
| `reason` | `TEXT` | 是 | - | 申请说明 |
| `status` | `VARCHAR(20)` | 是 | `'PENDING'` | 枚举：`PENDING` / `APPROVED` / `REJECTED` |
| `reviewer_id` | `UUID` | 否 | FK | 审核管理员 `users.id` |
| `review_comment` | `TEXT` | 否 | `NULL` | 审核意见 |
| `reviewed_at` | `TIMESTAMPTZ` | 否 | `NULL` | 审核时间 |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 提交时间 |

- **索引**：`idx_role_apps_tenant_status (tenant_id, status)`、`idx_role_apps_user (user_id)`

---

### 3.4 `conversations`（AI 对话会话表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 会话 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `user_id` | `UUID` | 是 | FK | 会话归属人 `users.id`（严格数据隔离锚点） |
| `title` | `VARCHAR(200)` | 是 | `'新对话'` | 会话标题（首轮提问后自动截取前 24 字生成，支持重命名） |
| `message_count` | `INTEGER` | 是 | `0` | 消息条数计数 |
| `last_message_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 最后活跃时间（用于侧边栏倒序排列） |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 创建时间 |
| `updated_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 更新时间 |

- **索引**：`idx_conversations_user_last_msg (user_id, last_message_at DESC)`

---

### 3.5 `messages`（会话消息明细表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 消息 ID |
| `conversation_id` | `UUID` | 是 | FK | 归属 `conversations.id` (`ON DELETE CASCADE`) |
| `role` | `VARCHAR(20)` | 是 | - | 枚举：`user` / `assistant` |
| `content` | `TEXT` | 是 | - | 消息正文内容（Markdown） |
| `intent_type` | `VARCHAR(32)` | 否 | `NULL` | 助手回复记录的识别意图：`CAMPUS_RAG` / `SERVICE_GUIDE` / `HYBRID` / `GENERAL` / `OUT_OF_SCOPE_PRIVATE` |
| `citations` | `JSONB` | 是 | `'[]'` | 结构化引用来源列表 `[{doc_id, title, source_url, publisher, published_at, snippet}]` |
| `model_name` | `VARCHAR(100)` | 否 | `NULL` | 实际响应的模型名称 |
| `is_fallback` | `BOOLEAN` | 是 | `false` | 是否经由备用模型容灾返回 |
| `prompt_tokens` | `INTEGER` | 是 | `0` | 输入 Token 消耗 |
| `completion_tokens` | `INTEGER` | 是 | `0` | 输出 Token 消耗 |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 创建时间 |

- **索引**：`idx_messages_conv_created (conversation_id, created_at ASC)`

---

### 3.6 `knowledge_categories`（知识库分类表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 分类 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `name` | `VARCHAR(64)` | 是 | - | 分类名称（如：教务管理、学生手册、奖助政策、生活服务） |
| `code` | `VARCHAR(64)` | 是 | - | 分类编码 |
| `sort_order` | `INTEGER` | 是 | `0` | 排序权重 |
| `description` | `VARCHAR(255)` | 否 | `NULL` | 分类说明 |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 创建时间 |

- **唯一索引**：`uq_kb_categories_tenant_code (tenant_id, code)`

---

### 3.7 `knowledge_documents`（校园知识库文档主表）

> **核心约束**：严格区分技术层面的 `processing_status`（处理状态）与业务层面的 `effective_status`（业务有效状态），防止过期政策被继续引用。

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 文档 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `category_id` | `UUID` | 否 | FK | 归属分类 `knowledge_categories.id` (`ON DELETE SET NULL`) |
| `title` | `VARCHAR(255)` | 是 | - | 文档展示标题 |
| `file_name` | `VARCHAR(255)` | 是 | - | 原始上传文件名 |
| `file_ext` | `VARCHAR(16)` | 是 | - | 文件类型：`pdf` / `docx` / `txt` / `md` |
| `file_size_bytes` | `BIGINT` | 是 | - | 文件字节大小 |
| `file_hash_sha256` | `CHAR(64)` | 是 | - | 文件内容 SHA-256 哈希 |
| `storage_path` | `VARCHAR(512)` | 是 | - | 服务端持久化存储相对路径 |
| `source_url` | `VARCHAR(1024)` | 否 | `NULL` | 学校官网原始来源 URL（引用卡片可点击跳转） |
| `publisher` | `VARCHAR(128)` | 否 | `NULL` | 发布单位（如：教务处、学生处） |
| `published_at` | `DATE` | 否 | `NULL` | 官方文件原始发布日期 |
| `expires_at` | `TIMESTAMPTZ` | 否 | `NULL` | 政策到期时间（空表示长期有效） |
| `processing_status` | `VARCHAR(20)` | 是 | `'PENDING'` | **处理状态**：`PENDING` / `PROCESSING` / `READY` / `FAILED` |
| `effective_status` | `VARCHAR(20)` | 是 | `'ACTIVE'` | **业务有效状态**：`ACTIVE`（现行有效）/ `INACTIVE`（停用）/ `EXPIRED`（已过期废止） |
| `chunk_count` | `INTEGER` | 是 | `0` | 成功切分并向量化的块数量 |
| `error_message` | `TEXT` | 否 | `NULL` | 解析或向量化失败原因详情（如扫描件提示） |
| `uploaded_by` | `UUID` | 是 | FK | 上传管理员 `users.id` |
| `indexed_at` | `TIMESTAMPTZ` | 否 | `NULL` | 最近一次完成向量索引时间 |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 上传时间 |
| `updated_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 更新时间 |

- **索引**：
  - `idx_kb_docs_retrieval_filter (tenant_id, processing_status, effective_status)`
  - `idx_kb_docs_category (tenant_id, category_id)`

---

### 3.8 `knowledge_chunks`（知识库文档向量切片表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 切片 ID |
| `tenant_id` | `UUID` | 是 | FK | 冗余租户 ID（加速向量预过滤） |
| `document_id` | `UUID` | 是 | FK | 关联 `knowledge_documents.id` (`ON DELETE CASCADE`) |
| `chunk_index` | `INTEGER` | 是 | - | 文档内块序号（从 0 递增） |
| `content` | `TEXT` | 是 | - | 包含标题上下文前缀的分段文本 |
| `token_count` | `INTEGER` | 是 | `0` | 块 Token 估算长度 |
| `page_number` | `INTEGER` | 否 | `NULL` | PDF 原始页码（便于精准溯源） |
| `metadata` | `JSONB` | 是 | `'{}'` | 扩展元数据（如小节标题） |
| `embedding` | `VECTOR(1024)` | 是 | - | Embedding 向量（默认标准 1024 维，由环境变量 `EMBEDDING_DIM` 对齐） |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 创建时间 |

- **核心索引**：
  - `idx_kb_chunks_doc (document_id, chunk_index)`
  - `idx_kb_chunks_tenant (tenant_id)`
  - **HNSW 向量索引**：
    ```sql
    CREATE INDEX idx_kb_chunks_embedding_hnsw
    ON knowledge_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
    ```

---

### 3.9 `notices`（校园通知公告表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 通知 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `title` | `VARCHAR(200)` | 是 | - | 通知标题 |
| `content` | `TEXT` | 是 | - | 通知正文（支持 Markdown） |
| `category` | `VARCHAR(64)` | 是 | `'综合通知'` | 分类标签（教务通知、学术讲座、校园生活等） |
| `status` | `VARCHAR(20)` | 是 | `'PUBLISHED'` | 枚举：`PUBLISHED`（已发布）/ `OFFLINE`（已下架） |
| `is_pinned` | `BOOLEAN` | 是 | `false` | 是否置顶（P1 字段预留，默认 `false`） |
| `expires_at` | `TIMESTAMPTZ` | 否 | `NULL` | 通知有效期截止时间（P1 字段预留） |
| `author_id` | `UUID` | 是 | FK | 发布人 `users.id`（教师或管理员） |
| `updated_by` | `UUID` | 否 | FK | 最后编辑或下架操作人 `users.id` |
| `published_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 发布时间 |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 创建时间 |
| `updated_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 更新时间 |

- **索引**：`idx_notices_tenant_status_pub (tenant_id, status, is_pinned DESC, published_at DESC)`

---

### 3.10 `faqs`（校园常见问题表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 问题 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `category` | `VARCHAR(64)` | 是 | `'常见问题'` | 问题分类 |
| `question` | `VARCHAR(500)` | 是 | - | 标准问题标题 |
| `answer` | `TEXT` | 是 | - | 官方标准解答（支持 Markdown） |
| `sort_order` | `INTEGER` | 是 | `0` | 展示排序（数值越小越靠前） |
| `status` | `VARCHAR(20)` | 是 | `'PUBLISHED'` | 枚举：`PUBLISHED` / `OFFLINE` |
| `created_by` | `UUID` | 是 | FK | 维护管理员 `users.id` |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 创建时间 |
| `updated_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 更新时间 |

- **索引**：`idx_faqs_tenant_status_sort (tenant_id, status, sort_order ASC)`

---

### 3.11 `service_guides`（校园办事指南表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 指南 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `title` | `VARCHAR(200)` | 是 | - | 办事事项名称（如：在校生学籍证明开具指南） |
| `category` | `VARCHAR(64)` | 是 | `'教务办事'` | 归属分类（教务、学工、财务、后勤、图书网络） |
| `department` | `VARCHAR(128)` | 是 | - | 主管部门名称 |
| `target_roles` | `VARCHAR(64)` | 是 | `'全体师生'` | 适用对象描述（如：本科生、全体教师） |
| `summary` | `VARCHAR(500)` | 否 | `NULL` | 事项简述 |
| `process_content` | `TEXT` | 是 | - | 详细办理流程、所需材料、办理地点与时间（Markdown） |
| `external_link` | `VARCHAR(1024)` | 否 | `NULL` | 校内对应线上系统外链（如有） |
| `sort_order` | `INTEGER` | 是 | `0` | 排序权重 |
| `status` | `VARCHAR(20)` | 是 | `'PUBLISHED'` | 枚举：`PUBLISHED` / `OFFLINE` |
| `created_by` | `UUID` | 是 | FK | 维护管理员 `users.id` |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 创建时间 |
| `updated_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 更新时间 |

- **索引**：`idx_guides_tenant_status_cat (tenant_id, status, category, sort_order ASC)`

---

### 3.12 `service_requests`（校园服务请求单表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 内部主键 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `request_no` | `VARCHAR(32)` | 是 | - | 唯一可读编号（格式：`SR-YYYYMMDD-XXXX`） |
| `requester_id` | `UUID` | 是 | FK | 提交人 `users.id` |
| `category` | `VARCHAR(64)` | 是 | `'综合咨询'` | 请求类型（事务咨询、资料补录建议、教学协助、设施反馈等） |
| `title` | `VARCHAR(200)` | 是 | - | 请求标题 |
| `description` | `TEXT` | 是 | - | 详细诉求描述 |
| `contact_info` | `VARCHAR(128)` | 否 | `NULL` | 选填联系方式（手机号/微信号/办公电话） |
| `status` | `VARCHAR(20)` | 是 | `'PENDING'` | 枚举：`PENDING`（待处理）/ `IN_PROGRESS`（处理中）/ `COMPLETED`（已完成）/ `REJECTED`（已驳回） |
| `assignee_id` | `UUID` | 否 | FK | 被指派处理人 `users.id`（教师或管理员） |
| `assigned_by` | `UUID` | 否 | FK | 指派管理员 `users.id` |
| `assigned_at` | `TIMESTAMPTZ` | 否 | `NULL` | 指派时间 |
| `resolution_note` | `TEXT` | 否 | `NULL` | 处理结果或驳回原因说明 |
| `resolved_at` | `TIMESTAMPTZ` | 否 | `NULL` | 完结/驳回时间 |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 提交时间 |
| `updated_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 更新时间 |

- **唯一索引**：`uq_service_requests_no (request_no)`
- **查询索引**：
  - `idx_sr_requester (requester_id, created_at DESC)`
  - `idx_sr_assignee_status (assignee_id, status, updated_at DESC)`
  - `idx_sr_tenant_status (tenant_id, status, created_at DESC)`

---

### 3.13 `ai_model_configs`（AI 模型供应商与主备配置表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 配置 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `name` | `VARCHAR(100)` | 是 | - | 配置展示别名（如：`DeepSeek-V3 主力`、`通义千问备用`） |
| `model_type` | `VARCHAR(20)` | 是 | `'CHAT'` | 枚举：`CHAT`（对话/路由生成）/ `EMBEDDING`（向量化） |
| `provider` | `VARCHAR(64)` | 是 | `'openai_compatible'` | 供应商标识（`deepseek`, `dashscope`, `zhipu`, `openai_compatible` 等） |
| `base_url` | `VARCHAR(512)` | 是 | - | API 基础地址（如 `https://api.deepseek.com/v1`） |
| `model_name` | `VARCHAR(128)` | 是 | - | 上游模型标识（如 `deepseek-chat`, `qwen-plus`, `text-embedding-v3`） |
| `encrypted_api_key` | `TEXT` | 是 | - | `AES-256-GCM` 加密后的 API Key 密文 |
| `api_key_Preview` | `VARCHAR(32)` | 是 | - | 脱敏预览串（如 `sk-****9f1a`） |
| `priority_role` | `VARCHAR(20)` | 是 | `'DISABLED'` | 枚举：`PRIMARY`（主模型）/ `BACKUP`（备用模型）/ `DISABLED`（停用） |
| `temperature` | `NUMERIC(3,2)` | 是 | `0.30` | 默认采样温度 |
| `max_tokens` | `INTEGER` | 是 | `2048` | 单次最大生成 Token 数 |
| `timeout_seconds` | `INTEGER` | 是 | `30` | 请求总超时秒数 |
| `input_price_per_1k` | `NUMERIC(10,6)` | 是 | `0` | 每千输入 Token 估算单价（元，用于成本统计） |
| `output_price_per_1k` | `NUMERIC(10,6)` | 是 | `0` | 每千输出 Token 估算单价（元） |
| `updated_by` | `UUID` | 否 | FK | 最后修改管理员 `users.id` |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 创建时间 |
| `updated_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 更新时间 |

- **部分唯一约束（防止同一租户同类型出现多个主模型或备用模型）**：
  ```sql
  CREATE UNIQUE INDEX uq_ai_models_active_role
  ON ai_model_configs (tenant_id, model_type, priority_role)
  WHERE priority_role IN ('PRIMARY', 'BACKUP');
  ```

---

### 3.14 `quota_policies`（角色每日 AI 额度策略表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 策略 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `role` | `VARCHAR(20)` | 是 | - | 角色：`STUDENT` / `TEACHER`（`ADMIN` 默认无限额） |
| `daily_request_limit` | `INTEGER` | 是 | - | 每日允许发起的 AI 对话请求次数上限（初始种子建议：学生 `30`，教师 `100`） |
| `rate_limit_per_minute` | `INTEGER` | 是 | `6` | 每分钟最大请求频率（防异常连击刷接口） |
| `max_input_chars` | `INTEGER` | 是 | `2000` | 单次用户输入最大字符数限制 |
| `updated_by` | `UUID` | 否 | FK | 最后调整管理员 `users.id` |
| `updated_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 更新时间 |

- **唯一索引**：`uq_quota_policies_tenant_role (tenant_id, role)`

---

### 3.15 `ai_usage_logs`（AI 调用明细、故障记录与成本流水表）

> **隐私安全设计**：本表**不保存用户提问与回答正文**，管理员可安全查询全校 Token 消耗、成本估算与模型报错详情而不触碰师生私人对话隐私。

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 流水 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `user_id` | `UUID` | 否 | FK | 触发用户 `users.id`（后台知识库 Embedding 任务可为管理员 ID） |
| `conversation_id` | `UUID` | 否 | FK | 关联会话 ID (`ON DELETE SET NULL`) |
| `usage_date` | `DATE` | 是 | - | 按 `Asia/Shanghai` 计算的自然日期（加速每日配额与日报表聚合） |
| `usage_type` | `VARCHAR(20)` | 是 | `'CHAT'` | 枚举：`CHAT` / `INTENT_ROUTER` / `EMBEDDING` |
| `provider` | `VARCHAR(64)` | 是 | - | 模型供应商 |
| `model_name` | `VARCHAR(128)` | 是 | - | 调用模型名 |
| `is_fallback` | `BOOLEAN` | 是 | `false` | 是否为备用模型故障接管调用 |
| `status` | `VARCHAR(20)` | 是 | - | 枚举：`SUCCESS` / `FAILED` |
| `error_code` | `VARCHAR(64)` | 否 | `NULL` | 失败错误分类码（如 `TIMEOUT`, `RATE_LIMIT_429`, `AUTH_ERROR`） |
| `error_detail` | `VARCHAR(500)` | 否 | `NULL` | 脱敏后的上游异常摘要（供排障使用） |
| `latency_ms` | `INTEGER` | 是 | `0` | 调用耗时（毫秒） |
| `prompt_tokens` | `INTEGER` | 是 | `0` | 输入 Token 数 |
| `completion_tokens` | `INTEGER` | 是 | `0` | 输出 Token 数 |
| `total_tokens` | `INTEGER` | 是 | `0` | 总 Token 数 |
| `estimated_cost` | `NUMERIC(12,6)` | 是 | `0` | 按当时单价折算的估算费用（元） |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 记录时间 |

- **索引**：
  - `idx_usage_user_date_type (user_id, usage_date, usage_type, status)`（每日配额精确核对索引）
  - `idx_usage_tenant_date_model (tenant_id, usage_date, model_name, status)`（管理端统计报表索引）

---

### 3.16 `audit_logs`（重要安全与管理操作审计日志表）

| 字段名 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `UUID` | 是 | PK | 审计记录 ID |
| `tenant_id` | `UUID` | 是 | FK | 归属租户 |
| `actor_id` | `UUID` | 是 | FK | 操作人 `users.id` |
| `action` | `VARCHAR(64)` | 是 | - | 动作标识（如 `USER_ROLE_CHANGE`, `USER_DISABLE`, `USER_PASSWORD_RESET`, `MODEL_CONFIG_UPDATE`, `QUOTA_UPDATE`, `DOC_EFFECTIVE_CHANGE`, `NOTICE_OFFLINE`） |
| `target_type` | `VARCHAR(64)` | 是 | - | 目标实体类型（`user`, `document`, `ai_model`, `notice`, `service_request`） |
| `target_id` | `VARCHAR(64)` | 否 | `NULL` | 目标实体 ID |
| `detail` | `JSONB` | 是 | `'{}'` | 变更前后关键字段脱敏摘要（严禁写入明文密码或明文 API Key） |
| `ip_address` | `VARCHAR(64)` | 否 | `NULL` | 客户端真实 IP |
| `created_at` | `TIMESTAMPTZ` | 是 | `NOW()` | 操作发生时间 |

- **索引**：`idx_audit_tenant_created (tenant_id, created_at DESC)`、`idx_audit_actor (actor_id, created_at DESC)`
