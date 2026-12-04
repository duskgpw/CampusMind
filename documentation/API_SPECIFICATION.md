# CampusMind 前后端 API 接口规范（API_SPECIFICATION.md）

- **文档版本**：V1.0
- **基础路径**：`/api/v1`
- **数据编码**：请求与常规响应统一使用 `application/json; charset=utf-8`；文件上传使用 `multipart/form-data`；流式对话使用 `text/event-stream`（SSE）。

---

## 一、全局接口约定

### 1.1 认证与通用请求头
- 需要认证的接口必须携带请求头：`Authorization: Bearer <access_token>`
- 可选租户头（为未来多校预留，MVP 缺省时自动绑定默认学校 `ynufe`）：`X-Tenant-Code: ynufe`
- 服务端在所有响应头中返回：`X-Request-ID: <uuid>`

### 1.2 统一 JSON 响应包络（Envelope）
所有非 SSE 流接口统一返回以下 JSON 结构：

```json
{
  "code": "OK",
  "message": "操作成功",
  "data": {},
  "request_id": "01936b84-7c20-7a11-9e42-112233445566"
}
```

分页列表接口的 `data` 统一格式为：
```json
{
  "items": [],
  "total": 42,
  "page": 1,
  "page_size": 20
}
```

### 1.3 标准 HTTP 状态码与业务错误码（`code`）映射

| HTTP 状态码 | 业务错误码 `code` | 含义与前端处理约定 |
| :---: | :--- | :--- |
| `200` / `201` | `OK` | 请求成功 |
| `400` | `VALIDATION_ERROR` / `BAD_REQUEST` | 参数校验失败或非法状态流转，直接展示 `message` |
| `401` | `UNAUTHORIZED` / `TOKEN_REVOKED` | 未登录、令牌过期或账号已被禁用，清理本地登录态并跳转登录页 |
| `403` | `FORBIDDEN` | 角色权限不足或跨用户越权访问私人数据 |
| `404` | `NOT_FOUND` | 目标资源不存在（或归属其他租户） |
| `413` | `FILE_TOO_LARGE` | 上传文档超过 20MB 限制 |
| `429` | `QUOTA_EXCEEDED` / `RATE_LIMITED` | **当日 AI 额度已用尽** 或 **触发高频防刷限流**，前端友好弹窗提示 |
| `503` | `AI_PROVIDER_UNAVAILABLE` | 主备 AI 模型均不可用或尚未配置可用模型 |
| `500` | `INTERNAL_ERROR` | 服务端未知异常（仅展示脱敏通用提示，详情通过 `request_id` 查日志） |

---

## 二、公共与系统探针接口

### 2.1 健康检查与学校公开配置
| 方法 | 路径 | 权限 | 说明 |
| :---: | :--- | :---: | :--- |
| `GET` | `/api/v1/health` | 公开 | 检查 API、PostgreSQL、Redis 连通性，返回 `{ status: "healthy", db: "up", redis: "up" }` |
| `GET` | `/api/v1/public/tenant` | 公开 | 获取当前学校名称（`name`）、欢迎语（`welcome_title`, `welcome_message`）、推荐问题（`suggested_questions`）及服务请求免责声明（`ticket_disclaimer`） |

---

## 三、账号认证与个人中心接口

### 3.1 认证接口（Auth）
| 方法 | 路径 | 权限 | 请求体核心字段 | 响应 `data` 说明 |
| :---: | :--- | :---: | :--- | :--- |
| `POST` | `/api/v1/auth/register` | 公开（限流） | `{ email, password(≥8位含字母数字), display_name, campus_id_no?, department? }` | 强制创建 `role="STUDENT"` 账号，返回 `{ access_token, token_type: "bearer", user }` |
| `POST` | `/api/v1/auth/login` | 公开（限流） | `{ email, password }` | 校验状态为 `ACTIVE` 后返回 `{ access_token, token_type: "bearer", user }` |
| `POST` | `/api/v1/auth/logout` | 已登录 | 无 | 将当前 JWT `jti` 写入 Redis 黑名单 |

### 3.2 个人资料与角色申请（Users / Me）
| 方法 | 路径 | 权限 | 说明 |
| :---: | :--- | :---: | :--- |
| `GET` | `/api/v1/users/me` | 已登录 | 返回当前用户信息 `id, email, display_name, campus_id_no, department, role, must_change_password` 及当日额度摘要 `quota: { limit, used, remaining, is_unlimited }` |
| `PATCH` | `/api/v1/users/me` | 已登录 | 修改本人 `display_name`, `campus_id_no`, `department`（**严禁通过此接口修改 `role` 或 `status`**） |
| `POST` | `/api/v1/users/me/password` | 已登录 | `{ old_password, new_password }` 修改本人密码并清除 `must_change_password` |
| `POST` | `/api/v1/users/me/role-applications` | `STUDENT` (P1) | `{ staff_no, department, reason }` 提交教师身份认证申请（存在 `PENDING` 申请时禁止重复提交） |
| `GET` | `/api/v1/users/me/role-applications` | 已登录 (P1) | 查看本人历史教师身份申请及审核意见 |

---

## 四、AI 智能助手与会话接口（Hybrid Chat & RAG）

### 4.1 会话管理（严格校验 `conversation.user_id == current_user.id`）
| 方法 | 路径 | 权限 | 说明 |
| :---: | :--- | :---: | :--- |
| `GET` | `/api/v1/conversations` | 已登录 | 分页获取**本人**历史会话列表（按 `last_message_at DESC` 排序） |
| `POST` | `/api/v1/conversations` | 已登录 | `{ title?: string }` 创建新会话，返回会话对象 |
| `GET` | `/api/v1/conversations/{conversation_id}` | 本人 | 返回会话信息及该会话下按时间正序排列的全部 `messages`（含每条助手回复的 `citations`） |
| `PATCH` | `/api/v1/conversations/{conversation_id}` | 本人 | `{ title: string }` 重命名本人会话 |
| `DELETE` | `/api/v1/conversations/{conversation_id}` | 本人 | 删除本人会话及关联消息 |
| `GET` | `/api/v1/quotas/me` | 已登录 | 查询本人今日 AI 额度详情 `{ role, daily_limit, used_today, remaining_today, is_unlimited, reset_at }` |

### 4.2 发送消息与流式响应协议（核心接口）
- **接口**：`POST /api/v1/conversations/{conversation_id}/messages`
- **权限**：会话归属人（执行高频限流校验 + 当日剩余额度校验）
- **请求体**：
  ```json
  {
    "content": "请问云南财经大学本科生补办学生证需要带什么材料？去哪里办？",
    "stream": true,
    "guide_context_id": null
  }
  ```
  *(注：`guide_context_id` 可选，从办事指南详情页点击“向 AI 追问”时传入，辅助精准检索)*

- **当 `stream: true` 时（默认生产模式，`Content-Type: text/event-stream`）**：
  服务端依次推送标准 SSE 事件帧（`event: <type>\ndata: <json>\n\n`）：
  1. `event: meta`（连接建立并完成意图分类后立即下发）：
     ```json
     {"user_message_id": "...", "intent_type": "CAMPUS_RAG", "stage": "retrieving_knowledge"}
     ```
  2. `event: citations`（若命中校园知识库有效文档，在生成前或生成完成后下发可信来源列表）：
     ```json
     {
       "citations": [
         {
           "document_id": "...",
           "title": "云南财经大学学生证管理办法（2025修订）",
           "publisher": "学生处",
           "published_at": "2025-09-01",
           "source_url": "https://www.ynufe.edu.cn/...",
           "snippet": "第十四条 学生证遗失补办需本人持身份证..."
         }
       ]
     }
     ```
  3. `event: delta`（逐块推送生成的 Markdown 文本增量）：
     ```json
     {"content": "根据《云南财经大学学生证管理办法》规定，补办流程如下：\n"}
     ```
  4. `event: done`（消息持久化与额度记账完成后下发）：
     ```json
     {
       "assistant_message_id": "...",
       "conversation_title": "本科生补办学生证材料与地点",
       "model_name": "deepseek-chat",
       "is_fallback": false,
       "usage": {"prompt_tokens": 840, "completion_tokens": 215},
       "remaining_quota": 29
     }
     ```
  5. `event: error`（流式异常兜底）：
     ```json
     {"code": "AI_PROVIDER_UNAVAILABLE", "message": "当前 AI 服务繁忙，请稍后再试"}
     ```

- **当 `stream: false` 时（供自动化集成测试或降级调用）**：
  返回标准 JSON 包络，`data` 包含完整的 `user_message`、`assistant_message`（内含 `content`, `intent_type`, `citations`）及 `remaining_quota`。

---

## 五、校园通知、常见问题（FAQ）与办事指南接口

### 5.1 校园通知（Notices）
| 方法 | 路径 | 权限 | 说明 |
| :---: | :--- | :---: | :--- |
| `GET` | `/api/v1/notices` | 已登录 | 分页查询 `status='PUBLISHED'` 且未过期的通知列表（支持 `category`, `keyword` 筛选，置顶优先） |
| `GET` | `/api/v1/notices/{notice_id}` | 已登录 | 查看单篇通知详情（包含 `author_name`, `published_at`） |
| `POST` | `/api/v1/notices` | `TEACHER` / `ADMIN` | `{ title, content, category, expires_at? }` 直接发布校园通知 |
| `PATCH` | `/api/v1/notices/{notice_id}` | 发布者本人 / `ADMIN` | 教师仅可编辑本人通知内容；管理员可编辑任意通知、置顶或将其 `status` 设为 `'OFFLINE'` 下架（写入审计日志） |
| `DELETE` | `/api/v1/notices/{notice_id}` | 发布者本人 / `ADMIN` | 删除通知（管理员删除他人通知写入审计日志） |

### 5.2 常见问题与办事指南（师生端只读接口）
| 方法 | 路径 | 权限 | 说明 |
| :---: | :--- | :---: | :--- |
| `GET` | `/api/v1/faqs` | 已登录 | 获取已发布的常见问题列表（支持 `category`, `keyword` 过滤） |
| `GET` | `/api/v1/guides` | 已登录 | 分页获取已发布的办事指南列表（支持 `category`, `keyword` 过滤） |
| `GET` | `/api/v1/guides/{guide_id}` | 已登录 | 获取办事指南完整流程详情 |

---

## 六、校园服务请求接口（Service Requests）

> **业务规则强约束**：前端提交页与详情页必须展示 `/api/v1/public/tenant` 返回的 `ticket_disclaimer`（明确请求提交不代表学校已正式受理或完成业务审批）。

| 方法 | 路径 | 权限 | 说明 |
| :---: | :--- | :---: | :--- |
| `POST` | `/api/v1/service-requests` | 已登录 | `{ category, title, description, contact_info? }` 提交请求，自动生成唯一 `request_no` (`SR-YYYYMMDD-XXXX`)，初始状态 `PENDING` |
| `GET` | `/api/v1/service-requests/my` | 已登录 | 分页查询**本人提交**的服务请求列表（支持按 `status` 筛选） |
| `GET` | `/api/v1/service-requests/assigned` | `TEACHER` / `ADMIN` | 分页查询**指派给本人处理**的服务请求列表（`assignee_id == current_user.id`） |
| `GET` | `/api/v1/service-requests/{request_id}` | 提交人 / 被指派人 / `ADMIN` | 查看请求详情、处理进度及处理结果说明（其他无关用户访问强制返回 `403`） |
| `PATCH` | `/api/v1/service-requests/{request_id}/process` | 被指派人 / `ADMIN` | `{ status: "IN_PROGRESS" \| "COMPLETED" \| "REJECTED", resolution_note: string }` 更新状态与处理反馈（标记为已完成或已驳回时 `resolution_note` 必填） |

---

## 七、管理后台专属接口（`/api/v1/admin/*`）

> **全局守卫**：本章节所有接口均强制通过 `require_role('ADMIN')` 后端中间件鉴权，非管理员调用一律返回 `403 FORBIDDEN`，且所有写操作自动记录 `audit_logs`。

### 7.1 用户、角色与身份审核管理
| 方法 | 路径 | 说明 |
| :---: | :--- | :--- |
| `GET` | `/api/v1/admin/users` | 分页查询用户列表（支持 `role`, `status`, `keyword` 搜索邮箱/姓名/学工号） |
| `POST` | `/api/v1/admin/users` | 管理员受控新增用户（可直接创建 `TEACHER` 或 `STUDENT` 账号） |
| `PATCH` | `/api/v1/admin/users/{user_id}/status` | `{ status: "ACTIVE" \| "DISABLED" }` 启用或禁用账号（禁止管理员禁用自己；禁用后立即在 Redis 吊销其会话） |
| `PATCH` | `/api/v1/admin/users/{user_id}/role` | `{ role: "STUDENT" \| "TEACHER" \| "ADMIN" }` 变更用户角色（禁止最后一个有效管理员自我降权） |
| `POST` | `/api/v1/admin/users/{user_id}/reset-password` | 为指定用户生成高强度临时密码并返回一次性明文供管理员线下告知，同时置 `must_change_password = true` |
| `GET` | `/api/v1/admin/role-applications` | (P1) 分页查询教师身份认证申请列表 |
| `PATCH` | `/api/v1/admin/role-applications/{app_id}` | (P1) `{ status: "APPROVED" \| "REJECTED", review_comment }` 审核通过时事务内同步将用户角色升级为 `TEACHER` |

### 7.2 校园知识库与文档生命周期管理
| 方法 | 路径 | 说明 |
| :---: | :--- | :--- |
| `GET` | `/api/v1/admin/knowledge/categories` | 获取全部知识库分类 |
| `POST` | `/api/v1/admin/knowledge/categories` | `{ name, code, sort_order, description? }` 新增分类 |
| `PATCH` | `/api/v1/admin/knowledge/categories/{cat_id}` | 编辑分类 |
| `DELETE` | `/api/v1/admin/knowledge/categories/{cat_id}` | 删除分类 |
| `GET` | `/api/v1/admin/knowledge/documents` | 分页查询文档列表（支持按 `category_id`, `processing_status`, `effective_status`, `keyword` 筛选） |
| `POST` | `/api/v1/admin/knowledge/documents` | `multipart/form-data` 上传文档（字段：`file`, `title`, `category_id?`, `source_url?`, `publisher?`, `published_at?`, `effective_status`, `expires_at?`），保存后异步触发解析向量化 |
| `GET` | `/api/v1/admin/knowledge/documents/{doc_id}` | 查看文档详情、切片统计及失败错误原因（支持预览前若干个文本切片核验解析质量） |
| `PATCH` | `/api/v1/admin/knowledge/documents/{doc_id}` | 更新文档元数据及**业务有效状态**（`effective_status: "ACTIVE" \| "INACTIVE" \| "EXPIRED"`），无需重跑向量立即生效 |
| `POST` | `/api/v1/admin/knowledge/documents/{doc_id}/reindex` | 重新投递异步解析与向量化任务（用于失败重试或更换模型后重索引） |
| `POST` | `/api/v1/admin/knowledge/reindex-all` | 一键批量重新索引当前租户所有有效文档（更换 Embedding 模型时使用） |
| `DELETE` | `/api/v1/admin/knowledge/documents/{doc_id}` | 彻底删除文档、级联清除全部向量切片及原文件 |

### 7.3 FAQ、办事指南、通知与服务请求调度管理
| 方法 | 路径 | 说明 |
| :---: | :--- | :--- |
| `GET/POST` | `/api/v1/admin/faqs` | 查询全部状态 FAQ / 新增 FAQ |
| `PATCH/DELETE` | `/api/v1/admin/faqs/{faq_id}` | 编辑、上下架或删除 FAQ |
| `GET/POST` | `/api/v1/admin/guides` | 查询全部状态办事指南 / 新增办事指南 |
| `PATCH/DELETE` | `/api/v1/admin/guides/{guide_id}` | 编辑、上下架或删除办事指南 |
| `GET` | `/api/v1/admin/notices` | 查看全校所有通知（含已下架 `OFFLINE` 状态） |
| `GET` | `/api/v1/admin/service-requests` | 分页查看全校所有服务请求（支持按状态、处理人、关键词筛选） |
| `PATCH` | `/api/v1/admin/service-requests/{request_id}/assign` | `{ assignee_id }` 将服务请求指派给指定的有效 `TEACHER` 或 `ADMIN`（状态若为 `PENDING` 则自动推进为 `IN_PROGRESS`） |

### 7.4 AI 模型配置、配额管理与统计审计
| 方法 | 路径 | 说明 |
| :---: | :--- | :--- |
| `GET` | `/api/v1/admin/ai-models` | 查询已配置的模型列表（仅返回 `api_key_preview`，**绝不返回明文 Key**） |
| `POST` | `/api/v1/admin/ai-models` | 新增模型配置（`name, model_type, provider, base_url, model_name, api_key, priority_role, temperature, max_tokens, input_price_per_1k, output_price_per_1k`） |
| `PATCH` | `/api/v1/admin/ai-models/{model_id}` | 修改模型参数、切换主备角色（`PRIMARY` / `BACKUP` / `DISABLED`）或更新 `api_key`（留空则保持原加密 Key 不变） |
| `DELETE` | `/api/v1/admin/ai-models/{model_id}` | 删除处于 `DISABLED` 状态的模型配置 |
| `POST` | `/api/v1/admin/ai-models/{model_id}/test` | 服务端发起最小连通性探测（Chat 发送极短 ping，Embedding 发送测试词），返回连通状态与延迟毫秒数 |
| `GET` | `/api/v1/admin/quota-policies` | 获取学生与教师的每日配额及分钟级限流配置 |
| `PUT` | `/api/v1/admin/quota-policies` | 批量更新角色每日额度与限流阈值（立即刷新 Redis 缓存生效） |
| `GET` | `/api/v1/admin/ai-usage/logs` | 分页查询模型调用流水与失败告警记录（不含任何聊天正文） |
| `GET` | `/api/v1/admin/ai-usage/stats` | (P1) 按日期范围聚合统计总调用数、成功率、主备切换次数、输入/输出 Token、按模型分布及估算费用 |
| `PATCH` | `/api/v1/admin/tenant` | 更新学校欢迎语、推荐问题列表与服务请求免责声明文案 |
| `GET` | `/api/v1/admin/audit-logs` | 分页查询重要管理动作安全审计日志 |
