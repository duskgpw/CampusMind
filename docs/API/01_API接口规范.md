# CampusMind API 接口规范（S2-04 交付物 · 冻结版）

- 文档版本：V1.0（冻结）｜日期：2026-12-04
- 组成：**基线** `documentation/API_SPECIFICATION.md` §1~§7（冻结继承）+ **本文件 §8 Agent 管理增补**
- 基础约定（引用基线）：统一包络 `{code,message,data,request_id}`；错误码表；JWT Bearer；分页 `{items,total,page,page_size}`；SSE 五类事件帧 `meta/citations/delta/done/error`（§4.2）。

---

## 一、基线端点清单（冻结继承）

| 章节 | 端点组 | 说明 |
|---|---|---|
| §2 | `/api/v1/health`、`/api/v1/public/tenant` | 健康检查/租户公开配置 |
| §3.1 | `/api/v1/auth/{register,login,logout}` | 认证（注册强制 STUDENT） |
| §3.2 | `/api/v1/users/me`、`/users/me/password` | 个人资料/改密 |
| §4.1 | `/api/v1/conversations/*`、`/api/v1/quotas/me` | 会话 CRUD + 当日额度 |
| §4.2 | `POST /api/v1/conversations/{id}/messages` | 消息（stream=true SSE / false 包络） |
| §5.1 | `/api/v1/notices`（含 admin） | 通知 |
| §5.2 | `/api/v1/faqs`、`/api/v1/guides`（含 admin） | FAQ/指南 |
| §6 | `/api/v1/service-requests/*`、`/api/v1/admin/service-requests/*` | 服务请求 |
| §7.1~§7.4 | `/api/v1/admin/{users, knowledge, ai-models, quota-policies, ai-usage, audit-logs, faqs, guides, notices, service-requests}` | 管理后台 |

> 字段级定义以基线原文为准，禁止增删字段；编码必须逐字段对齐。

## 二、§8 Agent 管理增补（新增契约，冻结）

前缀 `/api/v1/admin/agents`（ADMIN 专属；`require_roles("ADMIN")`）。全部响应统一 Envelope。

### 8.1 数据结构

```json
// AgentOut
{ "id":"uuid", "agent_key":"string", "display_name":"string", "duty_prompt":"string",
  "supported_intents":["CAMPUS_RAG"], "tool_whitelist":["kb_search"], "model_type":"CHAT",
  "enabled":true, "sort_order":0, "created_at":"ISO", "updated_at":"ISO",
  "is_builtin":true }
// AgentRunLogOut
{ "id":"uuid", "task_id":"uuid", "conversation_id":"uuid|null", "user_id":"uuid|null",
  "route_decision":"CAMPUS_RAG", "agents_involved":["master","campus_qa"],
  "execution_mode":"SEQUENTIAL", "duration_ms":1234, "status":"SUCCESS",
  "result_summary":"...", "error_code":null, "created_at":"ISO" }
```

### 8.2 端点

| 方法 | 路径 | 请求 | 响应 data | 约束 |
|---|---|---|---|---|
| GET | `/api/v1/admin/agents` | query: `enabled?` | `AgentOut[]`（按 sort_order 升序） | ADMIN |
| POST | `/api/v1/admin/agents` | `{agent_key, display_name, duty_prompt, supported_intents[], tool_whitelist[], model_type?, sort_order?}` | `AgentOut`（201） | `agent_key` 租户内唯一冲突→400；`campus_qa/academic/campus_life/service/master` 为保留键（已存在则冲突） |
| PATCH | `/api/v1/admin/agents/{id}` | 部分字段（同 POST 可选） | `AgentOut` | 跨租户/不存在→404 |
| DELETE | `/api/v1/admin/agents/{id}` | — | `null` | 内置五类 Agent 禁止删除（400 `BUILTIN_AGENT_PROTECTED`）；仅可禁用 |
| POST | `/api/v1/admin/agents/{id}/toggle` | `{enabled: bool}` | `AgentOut` | 禁用 master 禁止（400） |
| POST | `/api/v1/admin/agents/{id}/test` | — | `{success: bool, latency_ms: int, message: string}` | 连通性探测，失败不抛 5xx |
| GET | `/api/v1/admin/agents/{id}/logs` | query: `page, page_size, status?` | `PageData[AgentRunLogOut]` | 按 created_at DESC |
| GET | `/api/v1/admin/agent-runs` | query: `page, page_size, status?, agent_key?, from?, to?` | `PageData[AgentRunLogOut]` | 全局执行日志（只读） |

### 8.3 业务规则（冻结）

1. 内置 Agent（`is_builtin=true` 判定：agent_key ∈ {master,campus_qa,academic,campus_life,service}）可编辑提示词/工具白名单/启停用，但不可删除；`master` 不可禁用；
2. 禁用 Agent 后对话调度自动跳过；若意图对应 Agent 全部禁用 → 降级 GENERAL 并写执行日志 status=PARTIAL；
3. 所有写操作（POST/PATCH/DELETE/toggle）与 AuditService 同事务写审计（`AGENT_CREATE/UPDATE/DELETE/TOGGLE`）；
4. 执行日志只读，不提供删除接口（审计完整性）；
5. 响应中禁止返回 `duty_prompt` 以外的任何密钥/敏感信息（提示词本身为管理员配置内容，允许返回）。

### 8.4 与对话链路的关系

- 对话 SSE 的 `meta` 帧增加可选字段：`stage`（routing/retrieving/agent_running/generating）与 `agents`（当前参与 agent_key 数组），向后兼容（旧客户端可忽略）；
- `done` 帧可附 `agents_involved`（数组）便于前端展示"由 XX Agent 协作完成"；
- 上述字段为**新增可选字段**，不改变既有五帧结构。

## 三、冻结声明

本文件与 `API_SPECIFICATION.md` 共同构成前后端唯一契约（冻结）。前端 `api-contract.md` 摘要同步更新；任何字段增删须 RFC 变更单并经项目负责人批准。阶段 3 起前后端并行开发必须以本契约为准，禁止自行定义接口。