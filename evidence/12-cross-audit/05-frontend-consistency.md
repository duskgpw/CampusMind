# T5 前后端一致性独立审计

> 审计角色：第二轮独立技术审计团队 · 前后端一致性审计员（T5）
> 审计方式：**只读**静态审计（未修改任何源码/配置；未运行 `pytest`、未运行 `npm build`/`tsc`，运行证据由 T1 独占）
> 结论标注口径：
> - 【代码证据|行号】：本次审计直接读取源码文件得到的证据，标注 `文件:行号`；
> - 【运行证据（历史）】：引用仓库已有运行记录（T1 第二轮结果尚未产出，本报告中该口径一律指向第一轮归档）；
> - 【推测】：基于代码推断但未实测验证的结论，单独标出。

---

## 范围与基线

| 项 | 值 | 证据 |
| --- | --- | --- |
| 仓库 | `D:\CampusMind` | — |
| 基线提交 | **`328a77f`**（`docs(audit): 第一阶段项目现状盘点基线（5 份文档）`） | 【代码证据】`git log --oneline -1` 输出 |
| 任务书标注基线 | `a990364`（与仓库实际 HEAD 不符） | 【代码证据】同上；本报告一律以实际 HEAD `328a77f` 为准，避免"以任务书数字冒充现状" |
| 后端装配点 | `backend/app/main.py:182-209`（23 个 router + health） | 【代码证据】`backend/app/main.py:170-209` |
| 前端 API 层 | `frontend/src/api/*.ts`（19 个文件） | 【代码证据】目录清单 |
| 前端页面 | 25 个 `.tsx`（auth 2 / workspace 6 / workspace/personal 7 / admin 10） | 【代码证据】`frontend/src/pages/**`；`frontend/src/App.tsx:12-39, 119-174` |
| 前端调用规模 | **110 个唯一「method+path」端点调用**（19 个 api 文件 + `hooks/useSSEChat.ts` + `hooks/useTenantConfig.ts` + `stores/authStore.ts` + `pages/admin/AdminAuditPage.tsx`） | 【代码证据】`grep -rn "request<" frontend/src/api` 逐条清点 |
| 后端端点规模 | 约 120 个端点（含 health），逐一与本报告对照表映射 | 【代码证据】`grep -rn "@router\.(get\|post\|put\|patch\|delete)"` |

**第一轮基线引用**：
- `docs/v1.1-planning/PROJECT_AUDIT.md`（#1-#14 功能表、第三部分验证状态）
- `evidence/11-project-audit/03_前后端接口与数据流盘点.md`（前端 API 真实连接后端 = 是；前端无 Mock 数据）
- `docs/v1.1-planning/review/V1.1_INDEPENDENT_REVIEW_DIFF.md`

**本报告问题分级**：
- **A** = 第一轮结论已过时/已被证伪（现状已修复或已扩展）
- **B** = 第一轮已指出且当前仍成立
- **C** = 第一轮未发现、本轮新增
- **D** = 第一轮结论存在夸大（"页面存在=功能完成"式误判）
- **E** = 信息不足，结论以【推测】标注

---

## 一、API 契约对照表（前端调用｜后端路由｜一致性｜证据）

> 说明：前端 `request<T>` 统一解包 `Envelope.data`（`frontend/src/api/client.ts:82-122`），下表"一致"判定包含 **路径 + HTTP 方法 + 关键响应字段**；仅当关键字段缺失/错名时判为"字段不符"。

### 1.1 认证 / 用户 / 租户配置

| 前端调用 | 后端路由 | 一致性 | 证据 |
| --- | --- | --- | --- |
| `authLogin` → `POST /api/v1/auth/login` | `auth/router.py:64` | ✅ | `frontend/src/api/auth.ts:6-8`；`stores/authStore.ts:38-45` |
| `authRegister` → `POST /api/v1/auth/register` | `auth/router.py:37` | ✅ | `frontend/src/api/auth.ts:10-12`；`authStore.ts:48-55` |
| `authLogout` → `POST /api/v1/auth/logout` | `auth/router.py:86` | ✅ | `frontend/src/api/auth.ts:14-16`；`authStore.ts:58-66` |
| `fetchMe` → `GET /api/v1/users/me` | `users/router.py:25` | ✅（字段含 `quota` 嵌套） | `stores/authStore.ts:68-72`；`users/schemas.py:46-56` |
| `updateMe` → `PATCH /api/v1/users/me` | `users/router.py:36` | ✅ | `api/users.ts:18-20`；`users/schemas.py:59-63` |
| `changePassword` → `POST /api/v1/users/me/password` | `users/router.py:51` | ✅ | `api/users.ts:22-24`；`users/schemas.py:66-68` |
| `useTenantConfig` → `GET /api/v1/public/tenant` | `tenants/router.py:15` | ✅（`name/welcome_title/welcome_message/suggested_questions/ticket_disclaimer` 五项全对上） | `hooks/useTenantConfig.ts:12`；`types/index.ts:159-165`；`tenants/schemas.py:6-11` |

### 1.2 通知 / FAQ / 办事指南

| 前端调用 | 后端路由 | 一致性 | 证据 |
| --- | --- | --- | --- |
| `listNotices` → `GET /api/v1/notices` | `notices/router.py:30` | ✅ | `api/notices.ts:13-15` |
| `publishNotice` → `POST /api/v1/notices`（TEACHER/ADMIN） | `notices/router.py:59` | ✅（`is_pinned` 不可在创建时提交，见 FE-07） | `api/notices.ts:26-28`；`notices/schemas.py:10-15` |
| `updateNotice` → `PATCH /api/v1/notices/{id}` | `notices/router.py:76` | ✅（后端支持 `is_pinned/status`） | `api/adminContent.ts:58-60`；`notices/schemas.py:18-25` |
| `deleteNotice` → `DELETE /api/v1/notices/{id}` | `notices/router.py:98` | ✅ | `api/adminContent.ts:62-64` |
| `listAdminNotices` → `GET /api/v1/admin/notices`（循环分页 100/页） | `notices/admin_router.py:27` | ✅（后端 `page_size le=100` 与前端一致） | `api/adminContent.ts:22-52`；`notices/admin_router.py:31` |
| `listAdminFaqs` / `createFaq` / `updateFaq` / `deleteFaq` → `/api/v1/admin/faqs`(GET/POST/PATCH/DELETE) | `guides/admin_router.py:39/58/71/87` | ✅ | `api/adminContent.ts:75-92` |
| `listAdminGuides` / CRUD → `/api/v1/admin/guides` | `guides/admin_router.py:103/122/135/151` | ✅（`external_link` 前端提交任意值，后端校验 http(s)，错误以 400 返回） | `api/adminContent.ts:107-124`；`guides/schemas.py:63-66` |
| `listGuides` → `GET /api/v1/guides` | `guides/router.py:39` | ✅ | `api/guides.ts:13-15` |
| `listFaqs` → `GET /api/v1/faqs`（无分页，返回数组） | `guides/router.py:26` | ✅（前端声明 `Faq[]`，与后端 `list[FaqOut]` 一致） | `api/guides.ts:24-26` |
| 【后端有 · 前端无调用】`GET /api/v1/notices/{id}` | `notices/router.py:47` | ⚠️ 无前端入口（列表已含 `content`，功能不受影响） | 见 FE-10 |
| 【后端有 · 前端无调用】`GET /api/v1/guides/{id}` | `guides/router.py:56` | ⚠️ 无前端入口（列表已含 `process_content`） | 见 FE-10 |

### 1.3 服务请求（师生 + 管理端）

| 前端调用 | 后端路由 | 一致性 | 证据 |
| --- | --- | --- | --- |
| `submitRequest` → `POST /api/v1/service-requests` | `tickets/router.py:29` | ✅ | `api/tickets.ts:13-15`；`tickets/schemas.py:15-19` |
| `listMyRequests` → `GET /api/v1/service-requests/my` | `tickets/router.py:47` | ✅ | `api/tickets.ts:25-27` |
| `listAssignedRequests` → `GET /api/v1/service-requests/assigned` | `tickets/router.py:73`（`require_roles("TEACHER","ADMIN")`） | ✅ | `api/tickets.ts:30-32`；`pages/workspace/ServiceRequestsPage.tsx:439` |
| `processRequest` → `PATCH /api/v1/service-requests/{id}/process` | `tickets/router.py:121` | ✅ | `api/tickets.ts:43-47`；`ServiceRequestsPage.tsx:448` |
| `listAdminServiceRequests` → `GET /api/v1/admin/service-requests` | `tickets/admin_router.py:31` | ✅ | `api/adminTickets.ts:16-20` |
| `assignServiceRequest` → `PATCH /api/v1/admin/service-requests/{id}/assign` | `tickets/admin_router.py:63-64` | ✅（前端 method `PATCH` 与后端一致） | `api/adminTickets.ts:23-28` |
| `listAssignableUsers` → `GET /api/v1/admin/users?role=&status=ACTIVE`（循环分页） | `users/admin_router.py:48` | ✅（后端 `role` 为 Literal 三值、`status` 两值） | `api/adminTickets.ts:47-66` |
| 【后端有 · 前端无调用】`GET /api/v1/service-requests/{id}` | `tickets/router.py:100` | ⚠️ 无前端入口（列表行已含全字段，仅少一次详情请求） | 对照表外，影响可忽略 |

### 1.4 配额 / AI 模型 / 用量

| 前端调用 | 后端路由 | 一致性 | 证据 |
| --- | --- | --- | --- |
| `getMyQuota` → `GET /api/v1/quotas/me` | `quotas/router.py:17` | ✅（`role/daily_limit/used_today/remaining_today/is_unlimited/reset_at` 与前端 `QuotaSummary` 逐字段一致） | `api/chat.ts:49-51`；`types/index.ts:69-76`；`quotas/schemas.py:10-16` |
| `getQuotaPolicies` → `GET /api/v1/admin/quota-policies` | `quotas/admin_router.py:25` | ⚠️ 前端类型多出幻影字段 `id`（后端无 `id`） | `api/adminAi.ts:55-62` vs `quotas/schemas.py:19-26`，见 FE-09 |
| `updateQuotaPolicies` → `PUT /api/v1/admin/quota-policies`（`{policies:[...]}`） | `quotas/admin_router.py:40` | ⚠️ 路径/体结构 ✅；前端声明 `Promise<void>` 而后端返回 `list[QuotaPolicyOut]` | `api/adminAi.ts:129-132`；`quotas/schemas.py:37-38`，见 FE-09 |
| `listAiModels` / `createAiModel` / `updateAiModel` / `deleteAiModel` / `testAiModel` | `ai_gateway/admin_router.py:24/39/58/82/103` | ✅（`api_key` 只写不读、读侧仅 `api_key_preview`） | `api/adminAi.ts:98-120`；`pages/admin/AdminModelsQuotasPage.tsx:391, 771-775` |
| `listUsageLogs` → `GET /api/v1/admin/ai-usage/logs` | `quotas/usage_router.py:24` | ✅（两处前端封装：`api/adminUsage.ts:78` 与 `api/adminAi.ts:136`，后者为死代码，见 FE-14） | `AdminModelsQuotasPage.tsx:195` 实际调用 `adminUsage` 版本 |
| `getUsageStats` → `GET /api/v1/admin/ai-usage/stats?days=` | `quotas/usage_router.py:77` | ✅（`range/totals/by_model/by_day/by_usage_type` 全对齐） | `api/adminUsage.ts:83-85`；`quotas/schemas.py:93-98`；`pages/admin/AdminAiUsagePage.tsx:63-104` |

### 1.5 知识库（管理端 + 个人端）

| 前端调用 | 后端路由 | 一致性 | 证据 |
| --- | --- | --- | --- |
| 分类 CRUD → `/api/v1/admin/knowledge/categories` | `knowledge/admin_router.py:53/70/90/111` | ✅（router 级 `dependencies=[Depends(require_roles("ADMIN"))]` 覆盖全部 11 端点） | `api/adminKnowledge.ts:82-105`；`knowledge/admin_router.py:32-36` |
| `listDocuments` → `GET .../documents`（`category_id/processing_status/effective_status/keyword`） | `knowledge/admin_router.py:134` 及 `:145-150` 参数 | ✅ | `api/adminKnowledge.ts:109-115`；`AdminKnowledgePage.tsx:565` |
| `uploadDocument` → `POST .../documents`（multipart） | `knowledge/admin_router.py:164`（`title/category_id/source_url/publisher/published_at/effective_status/expires_at` 均为 Form） | ✅ | `api/adminKnowledge.ts:118-123`；`AdminKnowledgePage.tsx:244` |
| `getDocument` → `GET .../documents/{id}` | `knowledge/admin_router.py:202` | ❌ **字段不符**：后端返回 `chunk_previews`，前端读取 `chunks`，且前端 `token_count` 后端不存在 | `api/adminKnowledge.ts:63-65`；`AdminKnowledgePage.tsx:999-1004`；`knowledge/schemas.py:76-78`；`knowledge/schemas.py:45-51`，**见 FE-01** |
| `updateDocument` → `PATCH .../documents/{id}` | `knowledge/admin_router.py:225` | ✅ | `api/adminKnowledge.ts:130-138` |
| `reindexDocument` / `reindexAll` | `knowledge/admin_router.py:246/267` | ✅（返回体带 `data`，前端声明 void） | `api/adminKnowledge.ts:141-148` |
| `deleteDocument` → `DELETE .../documents/{id}` | `knowledge/admin_router.py:284` | ✅ | `api/adminKnowledge.ts:151-153` |
| 个人知识库 5 端点（list/get/upload/reindex/delete） | `personal/knowledge_router.py:70/91/120/143/162` | ✅（`chunk_previews` 在个人端前端类型中命名正确） | `api/personal.ts:521-552`；`personal/knowledge_router.py:57-59` |

### 1.6 对话 / Agent / 审计

| 前端调用 | 后端路由 | 一致性 | 证据 |
| --- | --- | --- | --- |
| `listConversations` → `GET /api/v1/conversations` | `chat/router.py:40` | ✅ | `api/chat.ts:19-23` |
| `createConversation` → `POST /api/v1/conversations` | `chat/router.py:60` | ✅ | `api/chat.ts:25-30` |
| `getConversation` → `GET /api/v1/conversations/{id}` | `chat/router.py:78`（`messages[]` 含 `citations`） | ✅ | `api/chat.ts:33-35`；`chat/schemas.py:41-56` |
| `renameConversation` → `PATCH` / `deleteConversation` → `DELETE` | `chat/router.py:93/111` | ✅（DELETE 后端回 `data:{id}`，前端声明 void，不影响运行） | `api/chat.ts:37-46` |
| `sendMessageNonStream` / SSE `POST /conversations/{id}/messages` | `chat/router.py:126-166`（`stream=false` 返回包络，`stream=true` 返回 SSE） | ✅（同一端点双模式，前端两条路径均存在） | `api/chat.ts:54-62`；`hooks/useSSEChat.ts:105-107` |
| Agent 列表/增/改/删/toggle/test/logs/agent-runs | `chat/agents/admin_agents_router.py:114/132/175/223/252/285/314/356` | ✅（`AgentOut` 含 `is_builtin`，与前端类型一致） | `api/adminAgents.ts:76-120`；`chat/agents/admin_schemas.py:43-57`；`admin_agents_router.py:50-64` |
| 【后端有 · 前端无调用】`GET /admin/agents/{id}/logs` | `admin_agents_router.py:314-354` | ⚠️ 无前端入口（页面只用全局 `/agent-runs`） | `pages/admin/AdminAgentsPage.tsx:164`，见 FE-06 |
| `AdminAuditPage` → `GET /api/v1/admin/audit-logs`（page/page_size） | `audit/router.py:23-47` | ✅ | `pages/admin/AdminAuditPage.tsx:32-33` |

### 1.7 个人域（档案 / 任务 / 日程 / 记忆 / 通知）

| 前端调用 | 后端路由 | 一致性 | 证据 |
| --- | --- | --- | --- |
| `getProfile` / `updateProfile` → `GET/PATCH /api/v1/personal/profile` | `personal/profile_router.py:47/57` | ✅（PATCH 白名单仅 `phone_mock/bio`，前端 payload 同） | `api/personal.ts:448-457`；`personal/schemas.py:52-58` |
| 偏好 list/upsert/delete | `personal/profile_router.py:72/84/99` | ✅ | `api/personal.ts:459-473`；`PersonalProfilePage.tsx:120/156/208` |
| 记忆 list/create/confirm/delete | `personal/profile_router.py:113/138/153/170` | ✅（`memory_source/is_confirmed` 由后端固定，前端不传） | `api/personal.ts:476-493`；`personal/schemas.py:86-92` |
| `listTasks` → `GET /api/v1/personal/tasks` | `personal/task_router.py:92` | ✅（`page/page_size/status/task_category` 全对齐） | `api/personal.ts:375-377`；`task_router.py:96-107` |
| `getTask` → `GET /api/v1/personal/tasks/{id}?trajectory_limit` | `personal/task_router.py:165` | ✅（`trajectory/trajectory_truncated/total_steps/confirmation` 与前端类型一致） | `api/personal.ts:379-383`；`task_service.py:220-224` |
| 【后端有 · 前端无封装】`POST /api/v1/personal/tasks`（manual/draft） | `personal/task_router.py:117` | ⚠️ `createTask()` 已封装（`api/personal.ts:385-391`）但**无任何页面调用** | 见 FE-03 |
| 【后端有 · 前端无封装】`PATCH /api/v1/personal/tasks/{id}` | `personal/task_router.py:178` | ⚠️ 前端甚至连 API 函数都没有（只有 `TaskUpdatePayload` 类型残留，`api/personal.ts:122-132`） | 见 FE-03 |
| `confirmTask` → `POST /api/v1/personal/tasks/{id}/confirm` | `personal/task_router.py:195`（`ConfirmRequest` 只收 `confirmation_nonce/overrides`） | ✅（`task_id` 走路径，body 多传 `task_id` 时被 Pydantic 忽略默认 `extra=ignore`） | `api/personal.ts:394-402`；`task_router.py:80-87`；`ConfirmationCard.tsx:68` |
| `cancelTask` → `POST /api/v1/personal/tasks/{id}/cancel` | `personal/task_router.py:212` | ✅ | `api/personal.ts:404-406`；`ConfirmationCard.tsx:88` |
| 日程 list/create/update/delete | `personal/task_router.py:224/240/252/265` | ✅（`include_courses`、`allow_conflict`、409 `SCHEDULE_CONFLICT` 均对齐） | `api/personal.ts:418-442`；`PersonalSchedulePage.tsx:95, 238-277, 619`；`schedule_service.py:12, 53` |
| `listExecutionRecords` → `GET /api/v1/personal/execution-records` | `personal/task_router.py:277` | ✅（`verification_passed` 三值 `true/false/null` 对齐） | `api/personal.ts:408-412`；`task_router.py:281` |
| 通知 list/read/read-all | `personal/notification_router.py:31/79/64` | ✅（`unread_only`、`read_at`、`updated_count` 对齐） | `api/personal.ts:499-515`；`personal/notification_schemas.py:13-28`；`PersonalNotificationsPage.tsx:60` |
| `adminPatchProfile` → `PATCH /api/v1/admin/personal-profiles/{userId}` | `personal/admin_router.py:59` | ⚠️ 端点存在，**无页面入口** | `api/adminPersonal.ts:26-34`，见 FE-04 |
| `reconcileTasks` → `POST /api/v1/admin/personal-tasks/reconcile` | `personal/admin_router.py:75` | ⚠️ 端点存在，**无页面入口** | `api/adminPersonal.ts:37-42`，见 FE-04 |
| `resetDemoEnv` → `POST /api/v1/admin/demo-env/reset`（`{force:true}`） | `personal/demo_router.py:48`（`force: Literal[True]`） | ✅ | `api/adminPersonal.ts:51-56`；`demo_router.py:37-41, 48-69` |

### 1.8 学生 / 教师业务端点

| 前端调用 | 后端路由 | 一致性 | 证据 |
| --- | --- | --- | --- |
| `getStudentSchedule/Exams/Grades/Scholarship` → `/api/v1/student/{schedule,exams,grades,scholarships/eligibility}` | `personal/student_router.py:70/82/94/106`（`require_roles("STUDENT")`） | ✅（行投影含 `is_mock_data`；奖学金含 `mock/is_mock_data`） | `api/student.ts:78-92`；`campus_sim/service.py:99,129,197,309-310,342` |
| `confirmStudyPlan` → `POST /api/v1/student/study-plans/confirm` | `personal/student_router.py:122` | ⚠️ 前端已封装，**无页面调用**（仅聊天确认卡走 `/personal/tasks/{id}/confirm`） | `api/student.ts:95-104`，见 FE-05 |
| `forwardRepairOrder` → `POST /api/v1/student/repair-orders` | `personal/student_router.py:139` | ⚠️ 同上，无页面调用 | `api/student.ts:107-116` |
| `getTeacherSchedule/Classes` → `/api/v1/teacher/{schedule,classes}` | `personal/teacher_router.py:79/91`（`require_roles("TEACHER")`） | ✅ | `api/teacher.ts:45-51` |
| `listTeacherNotifications` → `GET /api/v1/teacher/notifications` | `personal/teacher_router.py:103`（数据源 `CampusSimService.get_teacher_notifications`） | ✅（字段与 `NotificationOut` 一致） | `api/teacher.ts:54-58`；`personal/notification_schemas.py:13-24` |
| `confirmTeacherNotification` → `POST /api/v1/teacher/notifications` | `personal/teacher_router.py:123` | ⚠️ 无页面调用 | `api/teacher.ts:61-70` |
| `forwardAssignmentReminder` → `POST /api/v1/teacher/assignments/{id}/reminders` | `personal/teacher_router.py:139` | ⚠️ 无页面调用 | `api/teacher.ts:73-86` |

**契约对照小结（计数口径：唯一 method+path）**
- 路径/方法命中率：**110 / 110 = 100%**（不存在"前端调用但后端 404 / 方法不符"的断点）。
- 响应关键字段严格一致的端点：**101 / 110 ≈ 91.8%**；其中 **1 个导致真实展示功能失效**（FE-01），其余 8 个为类型声明层偏差（不影响运行，见 FE-09）。
- 前端调用 `POST /personal/tasks/{id}/confirm` 时 body 额外携带 `task_id`（`api/personal.ts:95-106`），后端 `ConfirmRequest` 未声明该字段——Pydantic 默认忽略多余字段，**不构成断点**，但契约上属"多传字段"（与 `docs` 中"只发 `{task_id, confirmation_nonce, overrides?}`"的表述存在文字级冲突）。

---

## 二、页面功能真实性（逐页：真实链路 / 仅展示 / 无入口）

**判定方法**：不以"页面存在 / 有按钮"作为判据，逐页追踪 `页面组件 → api 函数 → 后端 router → service/ORM`，并检查写操作是否真的产生 POST/PATCH/DELETE。

### 2.1 认证（2 页）

| 页面 | 链路 | 判定 | 证据 |
| --- | --- | --- | --- |
| `auth/LoginPage.tsx` | `useAuthStore.login` → `POST /auth/login` → 262/401 错误 toast | 真实链路（落 JWT → localStorage `cm_token`） | `LoginPage.tsx:1-102`（表单 → store）；`authStore.ts:37-45`；`client.ts:34-40` |
| `auth/RegisterPage.tsx` | `useAuthStore.register` → `POST /auth/register`（STUDENT 自助注册） | 真实链路（注册即登录，后端发 token） | `authStore.ts:47-55`；`auth/router.py:37-60` |

### 2.2 师生工作台（6 页）

| 页面 | 链路 | 判定 | 证据 |
| --- | --- | --- | --- |
| `workspace/DashboardPage.tsx` | `listNotices` + `listGuides` + `listMyRequests` + `useTenantConfig` | 真实链路；**无本地硬编码业务数据**（仅状态文案常量 `ACTIVE_STATUS_LABEL`） | `DashboardPage.tsx:42-62, 25-30` |
| `workspace/ChatPage.tsx` | 会话 CRUD + SSE + 确认卡 + 引用卡 + 额度徽章 | 真实链路（见第三章） | `ChatPage.tsx:132-141, 270-380, 688-699` |
| `workspace/NoticesPage.tsx` | `listNotices` + `publishNotice`（`canPublish = TEACHER|ADMIN`） | 真实链路（发布写库，后端二次校验角色） | `NoticesPage.tsx:5, 202, 214-224, 248`；`notices/router.py:59-73` |
| `workspace/GuidesFaqPage.tsx` | `listGuides` + `listFaqs`；"向 AI 追问"跳转带 `guide_context_id` | 真实链路 + 真实上下文透传 | `GuidesFaqPage.tsx:6, 160-164`；`chat/schemas.py:64` |
| `workspace/ServiceRequestsPage.tsx` | `submitRequest` + `listMyRequests` + `listAssignedRequests` + `processRequest` | 真实链路（教师/管理员处理真实推进状态） | `ServiceRequestsPage.tsx:6-9, 150, 439-448`；`tickets/router.py:29, 73, 121` |
| `workspace/ProfilePage.tsx` | `updateMe` + `changePassword` + `fetchMe` | 真实链路（改密后提示重新登录；`must_change_password` 仅提示） | `ProfilePage.tsx:4-5, 60-62, 131`；`users/router.py:36, 51` |

### 2.3 个人工作台（7 页）

| 页面 | 链路 | 判定 | 证据 |
| --- | --- | --- | --- |
| `personal/PersonalProfilePage.tsx` | 档案 PATCH + 偏好 CRUD + 记忆 list/confirm/delete | 真实链路；演示档案展示"演示数据"Badge | `PersonalProfilePage.tsx:120-208, 262` |
| `personal/PersonalTasksPage.tsx` | `listTasks` / `getTask`（轨迹）/ `confirmTask`（nonce）/ `cancelTask` / `listExecutionRecords` | 真实链路（**只读 + 确认/取消**；无"新建任务、编辑任务"入口） | `PersonalTasksPage.tsx:215-277, 496-497`；见 FE-03 |
| `personal/PersonalSchedulePage.tsx` | `listSchedules(include_courses)` + create/update/delete + 409 冲突采用二次确认 | 真实链路（409 不落库 → 弹窗允许 `allow_conflict` 重提） | `PersonalSchedulePage.tsx:95, 219, 238-277, 619`；`schedule_service.py:12, 53` |
| `personal/PersonalKnowledgePage.tsx` | 个人知识库 list/upload/get/reindex/delete | 真实链路（multipart 上传 + 异步解析状态轮询由查询刷新） | `PersonalKnowledgePage.tsx:138-177`；`personal/knowledge_router.py:70-177` |
| `personal/PersonalNotificationsPage.tsx` | `listNotifications(unread_only)` + `markNotificationRead` + `markAllNotificationsRead` | 真实链路 | `PersonalNotificationsPage.tsx:54-74`；`notification_router.py:31-79` |
| `personal/StudentDemoPage.tsx` | 学生 4 个只读端点；非 STUDENT 角色 → `DemoGuard`（不挂载查询，避免 403） | **只读演示页**（明确标注 `DEMO_BANNER` + `MockBadge`）；无写入口 | `StudentDemoPage.tsx:14, 21, 40-56, 191, 218, 362-364` |
| `personal/TeacherDemoPage.tsx` | 教师 3 个只读端点；非 TEACHER → `DemoGuard` | **只读演示页**（同标注），无写入口 | `TeacherDemoPage.tsx:21, 52, 81, 164, 230, 323-325` |

### 2.4 管理端（10 页）

| 页面 | 链路 | 判定 | 证据 |
| --- | --- | --- | --- |
| `admin/AdminUsersPage.tsx` | list/create/status/role/reset-password（写操作二次确认） | 真实链路（写操作走后端 `require_roles("ADMIN")` + 审计） | `AdminUsersPage.tsx:98-103, 154-192`；`users/admin_router.py:48-155` |
| `admin/AdminKnowledgePage.tsx` | 分类 CRUD + 文档上传/元数据/重索引/删除/详情 | **真实链路，但详情页切片预览失效**（FE-01） | `AdminKnowledgePage.tsx:244-329, 999-1004` |
| `admin/AdminNoticesPage.tsx` | 全量列表（含 OFFLINE）+ 发布/编辑/置顶/下架/恢复/删除（删除/下架二次确认） | 真实链路；创建时置顶勾选不生效（FE-07） | `AdminNoticesPage.tsx:105-190, 200-230` |
| `admin/AdminGuidesPage.tsx` | FAQ / 指南 CRUD + 上下架（二次确认） | 真实链路 | `AdminGuidesPage.tsx:156-310, 356-516, 708` |
| `admin/AdminTicketsPage.tsx` | 全校列表 + 指派（候选人为 ADMIN/TEACHER 全量分页）+ 处理 | 真实链路 | `AdminTicketsPage.tsx:89-218, 332-426`；`tickets/admin_router.py:31-87` |
| `admin/AdminModelsQuotasPage.tsx` | 模型 CRUD/test + 配额批量 PUT + 用量流水分页 | 真实链路（`api_key` 掩码回显、留空保持原 Key） | `AdminModelsQuotasPage.tsx:156-310, 391, 195` |
| `admin/AdminAgentsPage.tsx` | Agent 列表/增/改/删/toggle/test + 全局运行日志分页 | 真实链路 | `AdminAgentsPage.tsx:141-284`；`admin_agents_router.py:114-380` |
| `admin/AdminAuditPage.tsx` | `GET /admin/audit-logs` 分页 | 真实链路（只读） | `AdminAuditPage.tsx:32-55`；`audit/router.py:23-61` |
| `admin/AdminDemoResetPage.tsx` | `resetDemoEnv` + 二次确认 + 清空全部 react-query 缓存 | 真实链路（后端 ADMIN 强制、`force` 恒 true） | `AdminDemoResetPage.tsx:57-119, 181-189`；`demo_router.py:48-69` |
| `admin/AdminAiUsagePage.tsx` | `getUsageStats(days)` 聚合看板（totals/by_model/by_day） | 真实链路（只读聚合，无正文） | `AdminAiUsagePage.tsx:63-104`；`quotas/usage_router.py:77-125` |

**页面功能真实性小结**
- 25 个页面中：**24 个存在真实读写链路**（写操作均命中后端写端点并落库）；**0 个"纯静态展示页"**；
- **1 个页面存在"链路通但展示字段失效"**（知识库详情切片预览，FE-01）；
- **不存在"按钮无后端"的假按钮**（所有提交型 onClick 均对应真实 api 函数；确认类弹窗只是 UI 状态）。
- 与第一轮的差异：第一轮 #12 记录管理端为 **8 页**且"缺少 AI 成本看板、模拟数据重置界面"（`docs/v1.1-planning/PROJECT_AUDIT.md:90`）；当前 HEAD 为 **10 页**，已包含 `ai-usage` 与 `demo-reset`（`App.tsx:168-169`、`AdminLayout.tsx:34-35`）→ **第一轮该结论已过时（A）**。

---

## 三、SSE 与确认交互一致性

### 3.1 事件帧契约

| 帧 | 后端产出 | 前端消费 | 一致性 | 证据 |
| --- | --- | --- | --- | --- |
| `meta` | `user_message_id/intent_type/stage/agents`（`route_source` 可选） | `onMeta` → 阶段文案 + 意图徽章 | ✅（前端 `stage?/agents?` 均声明可选） | `chat/service.py:370-380`；`api/sse.ts:6-12`；`ChatPage.tsx:589-592` |
| `citations` | `{citations:[...]}` | `onCitations` 累加 → `CitationCard`（`scope` 区分公共/个人库） | ✅ | `chat/service.py:397-399`；`api/sse.ts:130-132`；`CitationCard.tsx:50-63` |
| `delta` | `{content}` | `onDelta` 增量拼接 | ✅ | `chat/service.py:394-396`；`useSSEChat.ts:117-120` |
| `tool_call` | `{phase,tool_name,ok?,summary?}`（`configurable.py:279` 透传） | 同 tool_name 的 `start` 行被 `end` 覆盖合并（避免重复行） | ✅（合并键 = `tool_name`，同名工具并发时会被错误合并，见 FE-15 说明） | `chat/skills/configurable.py:279`；`useSSEChat.ts:121-135`；`ChatPage.tsx:609-637` |
| `confirmation_required` | `{task_id,action_type,nonce,title?,preview?}` | `ConfirmationCard`（确认/取消 + 失败保留 card + 展示 code/message） | ✅ | `api/sse.ts:39-46`；`ConfirmationCard.tsx:41-96`；`ChatPage.tsx:688-699` |
| `done` | `assistant_message_id/conversation_title/model_name/is_fallback/usage/remaining_quota/agents_involved` | 定稿 assistant 气泡 + 额度本地微调 | ✅ | `chat/service.py:421-446`；`api/sse.ts:14-23`；`ChatPage.tsx:314-350` |
| `error` | `{code,message}`（业务异常 code 透传） | `localErrors` 行 + toast（不消耗额度） | ✅ | `chat/service.py:500-512`；`api/sse.ts:146-148`；`ChatPage.tsx:380-396` |

### 3.2 双气泡与去重

- 用户气泡：SSE 期间用本地 `pendingUser` 占位；`done` 后用 `meta.user_message_id` 生成正式用户气泡，并以 `hasStreamedUserInMessages` / `hasPendingAtTail` 双重判定避免"双气泡"重复（`ChatPage.tsx:639-667`）。**与后端 `meta` 帧先于正文下发一致**（`chat/service.py:378` 在 delta 前 yield）→ ✅。
- 消息合并使用 `appendUniqueMessages` 按 id 去重（`ChatPage.tsx:71-74`），避免"发送后刷新详情"重复插入 → ✅。
- 中断（手动/异常）：前端保留已生成部分内容并加斜体标注；后端在 `CancelledError` 时 `_persist_partial` 落库且不写 `done`（`chat/service.py:495-498`）→ 语义一致 ✅。

### 3.3 确认状态机一致性

| 环节 | 前端 | 后端 | 一致性 |
| --- | --- | --- | --- |
| 待确认判定 | `detail.status === 'awaiting_confirmation' && nonce != null`（`PersonalTasksPage.tsx:274-276`） | `TaskCreateOut.confirmation.nonce` 仅 draft 下发（`task_service.py:213-217`） | ✅ |
| 确认提交 | 仅 `{task_id(路径), confirmation_nonce, overrides?}`（`ConfirmationCard.tsx:68`、`api/personal.ts:95-106`） | `ConfirmRequest` 只声明 `confirmation_nonce/overrides`（`task_router.py:80-87`）；业务写入由执行器完成，缺 nonce → 409 `CONFIRMATION_REQUIRED`（`task_service.py:100`） | ✅（nonce 不作为授权依据，由服务端校验归属/状态） |
| 取消旁路 | 仅 `pending / awaiting_confirmation` 可取消（`PersonalTasksPage.tsx:276-277`） | 后端取消旁路同口径 | ✅（注释与实现同源，T3 复核执行器） |
| 确认失败 | 保留卡片 + `code/message`（`ConfirmationCard.tsx:128-136`） | `AppError` 统一包络（`main.py:86-93`） | ✅ |
| 重复确认 | 卡片 `locked` 后禁用按钮（`ConfirmationCard.tsx:61, 175`） | 执行器幂等/`duplicate` 字段（`task_service.py:237`） | ✅（前端仅体验层，幂等由后端保证） |

### 3.4 状态与错误处理

| 场景 | 前端行为 | 证据 | 一致性评估 |
| --- | --- | --- | --- |
| 401 | `handleUnauthorized()` 清 token 并跳 `/login`（登录/注册页自身不跳） | `client.ts:43-49, 112`；`sse.ts:88-91` | ✅ |
| 403 | 统一 `toast`（无专门引导/无路由回退） | `ChatPage.tsx:249-266`；`client.ts:111-119` | ⚠️ 后端 `require_roles` 大量 403，前端仅通用文案（体验层，见 FE-12） |
| 429（配额/限流） | `QUOTA_EXCEEDED` → 额度 toast + invalidate 额度查询；`RATE_LIMITED` → 频率 toast | `ChatPage.tsx:255-263`；`common/exceptions.py:60,65` | ✅（后端在 SSE 开始前 `precheck_message`，保证 429 走标准包络：`chat/router.py:143-144`） |
| 网络异常 | `NETWORK_ERROR` 统一文案 | `client.ts:97-102` | ✅ |
| 流中断（非预期） | `interrupted('unexpected')` → 保留部分内容 + 提示"网络或上游异常" | `useSSEChat.ts:171-180`；`ChatPage.tsx:355-378` | ✅ |
| **断线重连** | **无自动重连**（无退避重试/Last-Event-ID/续传），用户需手动重发 | `useSSEChat.ts:88-181`、`ChatPage.tsx:270-420` 中无 retry | ⚠️ 见 FE-11 |
| 加载/空态 | 25 页均有 Skeleton/加载文案/空态分支（抽查 Dashboard/Chat/Admin 各页） | `DashboardPage.tsx:155-165, 202-206, 247-256`；`ChatPage.tsx:490-496, 701-705` | ✅ |
| 写操作确认 | 通知下架/恢复/删除、用户禁用/改角色/重置密码、Agent 删除、指南删除、演示重置、日程冲突覆盖均有二次确认弹窗 | `AdminNoticesPage.tsx:180-195`；`AdminUsersPage.tsx:387-394`；`AdminAgentsPage.tsx:284`；`AdminDemoResetPage.tsx:181-189`；`PersonalSchedulePage.tsx:619` | ✅ |
| `must_change_password` | 仅 ProfilePage 顶部提示，未强制跳转/拦截其他页 | `ProfilePage.tsx:131`；`App.tsx:50-105` 无该分支 | ⚠️ 见 FE-13（后端允许登录后继续使用，前端不强制） |

---

## 四、模拟/演示数据边界

### 4.1 前端硬编码业务数据

- 全仓 `grep -rn "mock|Mock|示例|演示|假数据|fake" frontend/src`：命中项全部为 `is_mock_data` 字段、`phone_mock` 字段、演示台文案与 `MockBadge` 组件，**未发现任何硬编码业务 Mock 数组/假响应/接口拦截器**（唯一硬编码数组为 `WEEKDAY_LABEL` 常量，`PersonalSchedulePage.tsx:46`、`StudentDemoPage.tsx:23`、`TeacherDemoPage.tsx:23`）→ 与第一轮结论一致（**A：第一轮结论成立**）。
- 【代码证据】`frontend/src/api/client.ts:82-122` 为真实 `fetch`，无 mock 分支；全仓无 `msw`/`axios-mock-adapter` 依赖引用。

### 4.2 后端演示数据来源与标识

| 数据 | 表/来源 | 是否带演示标记 | 前端表现 | 证据 |
| --- | --- | --- | --- | --- |
| 课表/考试/成绩/奖学金 | `sim_courses/sim_enrollments/sim_exams/sim_grades` | ✅ `is_mock_data` 列，学生端 API 行投影显式返回 | 学生演示台逐行 `MockBadge` | `campus_sim/service.py:99,129,197,309-310,342`；`StudentDemoPage.tsx:191,272,296` |
| 教师授课/班级 | `sim_courses/sim_classes` | ✅ `is_mock_data` | 教师演示台逐行 `MockBadge` | `campus_sim/service.py:197`；`TeacherDemoPage.tsx:164` |
| 个人档案 | `personal_profiles.is_mock_data` | ✅ | 个人档案页 `演示数据` Badge | `PersonalProfilePage.tsx:262` |
| 业务通知（班级通知/作业提醒等） | `business_notifications.is_mock_data` | ✅ | 教师演示台通知列表含 `is_mock_data` 行标记 | `campus_sim/seed_data.py:386`；`TeacherDemoPage.tsx:164` |
| **个人日程页的"本学期课程安排"** | `sim_courses`（`personal/schedule_service.py:329-351`） | ❌ **`CourseBlockOut` 无 `is_mock_data` 字段**（`schedule_service.py:110-121`），前端也无任何标注 | **以"本学期课程安排"正常展示，看起来像真实课表** | `schedule_service.py:110-121,329-351`；`PersonalSchedulePage.tsx:170-200,382-386` → **FE-02** |

### 4.3 演示重置的权限与影响面

| 维度 | 结论 | 证据 |
| --- | --- | --- |
| 前端入口 | 仅 `/admin/demo-reset`，位于 `RequireAdmin` 路由组内（非 ADMIN 无法渲染） | `App.tsx:107-113, 148-172` |
| 后端权限 | `current_user: User = Depends(require_roles("ADMIN"))`，**非仅前端隐藏** | `personal/demo_router.py:48-53` |
| 请求约束 | `DemoResetRequest.force: Literal[True]`，省略 body 等价 `{force:true}`；显式 false → 422 | `demo_router.py:37-41, 51-56` |
| 清理范围 | 本租户内 `is_mock_data=true` 的 `sim_*/business_*`、演示日程/任务，以及"演示邮箱且无真实档案/无外部引用"的账号；删除用户前检查对话/文档/工单等引用 | `campus_sim/seed_data.py:3-12, 431-500`；`demo_router.py:57` |
| 幂等 | `force=True` 先清后建，重复调用 `counts` 不翻倍 | `seed_data.py:504-511`；`demo_router.py:57-58` |
| 影响面风险 | 重置会使**当前租户全部演示账号的档案/任务/日程被重建**；若运维/演示中将真实数据误标 `is_mock_data`，会被一并删除 | 【推测】`seed_data.py:478, 494` 的 `is_mock_data.is_(True)` 条件；真实数据被误标的可能性由 T4 业务隔离审计复核 |
| 前端交互 | 二次确认弹窗 + 成功后 `invalidateQueries()` 全量失效缓存（避免读到旧数据） | `AdminDemoResetPage.tsx:56-74, 181-189` |

**模拟数据边界结论**：
1. 演示数据在 API 层有 `is_mock_data`/`mock` 双标记，学生/教师演示台、个人档案页均以 Badge 明示，**不存在"演示数据冒充真实校务认定"的整体性欺骗**；
2. **唯一例外是个人日程页的课程表**：课程块既未返回 `is_mock_data`，UI 也未标注，且标题写"本学期课程安排"（`PersonalSchedulePage.tsx:382`），对演示账号而言会被理解为真实课表 → **FE-02（中）**；
3. 课程表在"真实学生/教师"账号下为空（`sim_courses` 只与演示账号的 `class_id/teacher_id/enrollment` 关联，`schedule_service.py:329-351`），因此不会扩散到真实业务账号 → 【推测】基于关联条件的推断，未实测。

---

## 五、权限守卫

### 5.1 前端守卫（体验层）

| 守卫 | 行为 | 可绕过性 | 证据 |
| --- | --- | --- | --- |
| `RequireAuth` | 无 token → `/login`；有 token 无 user → `fetchMe` 静默恢复，5xx 显示重试 | 仅需伪造 localStorage token 即可进入"渲染"，但所有数据请求会被后端 401 | `App.tsx:50-105` |
| `RequireAdmin` | `user.role !== 'ADMIN'` → `/app` | **可绕过**（token 属真实非 ADMIN 用户时手动构造 `/admin/*` 会渲染页面框架，但页面内所有请求 403） | `App.tsx:107-113` |
| 演示台页面守卫 | `StudentDemoPage/TeacherDemoPage` 非对应角色 → `DemoGuard`（不挂载查询，避免 403 噪声） | 可绕过（同上），后端 `require_roles` 兜底 | `StudentDemoPage.tsx:362-364`；`TeacherDemoPage.tsx:323-325` |

### 5.2 后端守卫（最终依赖）

- 全部管理端点均有服务端角色校验：`ai_gateway/admin_router.py`（5/5）、`quotas/admin_router.py`（2/2）、`quotas/usage_router.py`（2/2）、`guides/admin_router.py`（8/8）、`knowledge/admin_router.py`（router 级依赖覆盖 11 个端点）、`notices/admin_router.py`（1/1）、`audit/router.py`（1/1）、`users/admin_router.py`（5/5）、`tickets/admin_router.py`（2/2）、`chat/agents/admin_agents_router.py`（router 级依赖覆盖 8 个）、`personal/admin_router.py`（2/2）、`personal/demo_router.py`（1/1）；学生/教师端 `require_roles("STUDENT")` / `require_roles("TEACHER")`（`student_router.py:73,85,97,109`；`teacher_router.py:82,94,106,126,142`）。【代码证据】逐文件 grep `require_roles("ADMIN")` 与装饰器计数比对。
- **不存在"仅前端隐藏而后端裸奔"的端点**：抽查 `GET /admin/knowledge/*`（`knowledge/admin_router.py:32-36`）、`POST /admin/demo-env/reset`（`demo_router.py:53`）、`PATCH /admin/personal-profiles/{id}`（`personal/admin_router.py:66`）均有依赖注入级守卫。
- 潜在越权需 T4 复核：【推测】`POST /api/v1/service-requests/{id}/process` 仅要求登录（`tickets/router.py:121-139`），是否限制"仅被指派人/管理员"取决于 `TicketService.process_request` 内部判定（T4 负责，本轮未展开）。

### 5.3 第一轮结论对照

- 第一轮"管理后台全部有 `require_roles("ADMIN")` 后端守卫与操作审计"（`PROJECT_AUDIT.md:90`）→ **本轮复核成立（A）**，且页面数已从 8 增至 10。

---

## 六、类型与前端质量风险

| 风险项 | 现象 | 影响 | 证据 |
| --- | --- | --- | --- |
| 知识库详情类型错名 | `KnowledgeDocumentDetail.chunks?` + `token_count`，后端 `chunk_previews` 且无 `token_count` | **展示功能失效**（切片预览永远空，"共 N 个"永不显示） | `api/adminKnowledge.ts:55-65`；`schemas.py:45-51,76-78`；`AdminKnowledgePage.tsx:999-1004` |
| 配额策略幻影字段 | `QuotaPolicy.id` / 前端以 `p.role` 作 key，后端无 `id` | 无运行影响（`id` 未被使用） | `api/adminAi.ts:55-62` vs `quotas/schemas.py:19-26` |
| 返回类型与声明不符 | `PUT /admin/quota-policies` 声明 `Promise<void>`，后端返回 list；`DELETE /conversations/{id}` 声明 void，后端返回 `{id}`；`reindex*` 同理 | 无运行影响（`request` 只取 `data`，调用方忽略） | `api/adminAi.ts:129-132`；`chat/router.py:119-123` |
| 响应类型字段不全 | `ResetPasswordResult` 缺 `user_id/must_change_password`；`AiUsageLog` 缺 `user_id/conversation_id`；`NonStreamMessageResult` 缺 `agents` | 页面未使用，无影响；但掩盖了后端已提供的信息 | `api/adminUsers.ts:42-44` vs `users/schemas.py:94-99`；`api/adminAi.ts:73-89` vs `quotas/schemas.py:41-60`；`api/chat.ts:12-16` vs `chat/schemas.py:67-73` |
| 死代码 API 封装 | `createTask`、`adminPatchProfile`、`reconcileTasks`、`listAgentLogs`、`confirmStudyPlan`、`forwardRepairOrder`、`confirmTeacherNotification`、`forwardAssignmentReminder`、`adminAi.listUsageLogs`、`getNotice/getGuide 详情` 均无页面调用 | 提高维护成本、误导"功能已完成"的判读 | 见 FE-03/04/05/06/14 与 §一 |
| `TaskUpdatePayload` 类型残留 | 定义了 `TaskUpdatePayload`（`api/personal.ts:122-132`）但无 `updateTask` 函数 | TS 严格模式下不报错（未被引用），属契约"半成品" | 同上 |
| tsc 严格性风险（静态研判，**未运行**） | `strict` 已启用时，`chunk_previews` 与 `chunks` 的错名**不会报错**（前者仅存在于后端）/ 若类型改为必填则会报错；`import.meta.env` 通过类型断言绕过（`client.ts:3-4`） | 依赖"类型正确"发现字段错名的策略在本项目失效 | `client.ts:3-4`；`api/adminKnowledge.ts:63-65`（T1 负责实跑 `tsc --noEmit`） |
| 陷阱：`request` 对 204/空体返回 `null` | `request<T>` 在无 JSON 时返回 `null as T` | 所有 `Promise<void>` 调用实际拿到 `null`，无运行影响 | `client.ts:104-121` |
| 前端无自动化单测 | 无 Vitest/Jest（第一轮已记录） | 字段错名类缺陷无自动化防护 | `PROJECT_AUDIT.md:69,102`（**A：第一轮结论成立**） |

---

## 七、问题清单（ID｜严重度｜证据｜第一轮结论｜A/B/C/D/E｜建议）

| ID | 严重度 | 问题 | 证据（前端 ↔ 后端） | 第一轮结论 | 分级 | 建议 |
| --- | --- | --- | --- | --- | --- | --- |
| **FE-01** | **高** | 管理端知识库详情**切片预览永远为空**：前端读 `docDetail.chunks`，后端字段为 `chunk_previews`；且前端使用的 `token_count` 后端不返回 | `frontend/src/api/adminKnowledge.ts:63-65` ↔ `backend/app/modules/knowledge/schemas.py:76-78`；`frontend/src/pages/admin/AdminKnowledgePage.tsx:999-1004` ↔ `backend/app/modules/knowledge/admin_router.py:202-223` | 第一轮未指出（`03_前后端接口与数据流盘点.md` 仅判"前端 API 真实连接后端=是"） | **C** | 将类型与页面改为 `chunk_previews`，删除或补 `token_count`（后端补 `token_count` 字段或前端改展示 `content.length`）；建议加一条"字段名一致性"静态检查 |
| **FE-02** | **中** | **个人日程页把演示课程当真实课表展示且无标注**：`CourseBlockOut` 不含 `is_mock_data`，UI 标题为"本学期课程安排" | `backend/app/modules/personal/schedule_service.py:110-121, 329-351` ↔ `frontend/src/pages/workspace/personal/PersonalSchedulePage.tsx:170-200, 382-386` | 第一轮判定"模拟数据已在类型层标注 `is_mock_data=true`，不冒充真实"（`03_...:72`）——**该结论对课程表不成立** | **C（并部分修正第一轮 A 为 D）** | ①`CourseBlockOut` 增 `is_mock_data` 并在课表卡片显示"演示"Badge；②或页面标题改为"演示课表（虚拟数据）"；③与 T4 确认 sim 课程是否会进入真实账号视图 |
| **FE-03** | **中** | **任务创建/编辑/手动完成无前端入口**：`createTask` 无页面调用；`PATCH /personal/tasks/{id}` 前端连 API 函数都没有 | `frontend/src/api/personal.ts:122-132, 385-391` ↔ `backend/app/modules/personal/task_router.py:117-176, 178-193`；`pages/workspace/personal/PersonalTasksPage.tsx`（仅 list/get/confirm/cancel） | 第一轮未指出 | **C** | 明确产品口径（任务只由 Agent 产生则删除死代码/类型）；若需人工建任务，在 `PersonalTasksPage` 增加"新建/编辑/标记完成"入口并补齐 `updateTask()` |
| **FE-04** | **中低** | 管理端个人域两个端点**无页面入口**：档案维护、超时任务对账 | `frontend/src/api/adminPersonal.ts:26-42` ↔ `backend/app/modules/personal/admin_router.py:59-88` | 第一轮未指出 | **C** | 在管理后台增加"个人档案维护（按用户）/任务对账"入口，或从 API 层移除并将契约标记为"仅运维/脚本调用" |
| **FE-05** | **中低** | 学生/教师 4 个**薄转发确认端点无 UI 入口**（学习计划确认、报修转发、班级通知发布、作业提醒），业务页为纯只读；实际动作只能通过聊天确认卡（走 `/personal/tasks/{id}/confirm`） | `frontend/src/api/student.ts:95-116`、`api/teacher.ts:61-86` ↔ `backend/app/modules/personal/student_router.py:122-158`、`teacher_router.py:123-170`；`StudentDemoPage.tsx`/`TeacherDemoPage.tsx` 无对应调用 | 第一轮未指出 | **C** | 明确"演示台只读"是否产品意图：若是，移除死代码；若否，在演示台补"确认执行"入口（需先有草案任务） |
| **FE-06** | **低** | `GET /admin/agents/{id}/logs` 无前端入口（页面只消费全局 `/agent-runs`） | `frontend/src/api/adminAgents.ts:105-113` ↔ `backend/app/modules/chat/agents/admin_agents_router.py:314-356`；`AdminAgentsPage.tsx:164` 仅 `listAgentRuns` | 第一轮未指出 | **C** | 复用 `listAgentLogs` 在 Agent 详情抽屉中展示，或删除该封装 |
| **FE-07** | **低** | 通知**创建时勾选"置顶"被静默丢弃**：`NoticeCreate` 无 `is_pinned`，前端创建 payload 也不含该字段，但表单有置顶开关 | `frontend/src/pages/admin/AdminNoticesPage.tsx:122-137` ↔ `backend/app/modules/notices/schemas.py:10-15`；`notices/router.py:59-73` | 第一轮未指出 | **C** | 创建后补一次 `PATCH {is_pinned}`，或后端 `NoticeCreate` 增 `is_pinned`（后者需 API 契约变更评审） |
| **FE-08** | **低** | 配额策略前端允许填 `0`，后端 `rate_limit_per_minute/max_input_chars` 要求 `ge=1` → 400 校验失败，前端只给通用 toast | `frontend/src/pages/admin/AdminModelsQuotasPage.tsx:299-311` ↔ `backend/app/modules/quotas/schemas.py:29-38` | 第一轮未指出 | **C** | 前端 `min=1` 校验并在提交前提示；或在错误处理中解析 `VALIDATION_ERROR.data.errors` 给出字段级提示 |
| **FE-09** | **低** | 多处类型声明偏差（`QuotaPolicy.id` 幻影、PUT quota `void` vs list、`ResetPasswordResult`/`AiUsageLog` 字段缺失、`DELETE conversation` void vs `{id}`、`ChatMessageData.agents` 未声明） | `api/adminAi.ts:55-62,129-132`；`api/adminUsers.ts:42-44`；`api/adminAi.ts:73-94`；`api/chat.ts:12-16,44-46` ↔ `quotas/schemas.py:19-38,41-60`；`users/schemas.py:94-99`；`chat/schemas.py:67-73` | 第一轮未指出 | **C** | 依 OpenAPI 生成前端类型（或至少补一条契约快照测试），消除手工漂移 |
| **FE-10** | **极低** | `GET /notices/{id}`、`GET /guides/{id}`、`GET /service-requests/{id}`、`GET /personal/notifications/{id}` 无前端入口（列表已含全字段） | `api/notices.ts`、`api/guides.ts`、`api/tickets.ts`、`api/personal.ts` 中无对应调用 ↔ `notices/router.py:47`、`guides/router.py:56`、`tickets/router.py:100`、`notification_router.py:50` | 第一轮未指出 | **C** | 无需修复；如做详情页/深链可直接复用 |
| **FE-11** | **低** | **SSE 无自动重连/续传**：非预期中断仅提示，用户需手动重发；且 `done` 后仅把 `used_today +1` 做本地估算（`remaining_today` 用服务端值） | `hooks/useSSEChat.ts:88-181`（无 retry/Last-Event-ID）；`ChatPage.tsx:333-343` | 第一轮未指出（第一轮仅验证"双气泡/tool_call 合并"修复） | **C** | 增加 `interrupted` 后的"重试"按钮（复用同 conversation）；`used_today` 以 `getMyQuota` 重取替代本地自增 |
| **FE-12** | **低** | 403 缺专门处理（无"权限不足"引导/路由回退），与后端大量 `require_roles` 403 仅靠通用 toast | `client.ts:111-119`；`ChatPage.tsx:249-266` | 第一轮未指出 | **C** | `ApiError.status===403` 时统一提示并（管理端）回退 `/app` |
| **FE-13** | **低** | `must_change_password=true` 仅提示，不强制改密页面/不拦截其他页 | `ProfilePage.tsx:131`；`App.tsx:50-113`（无分支）；后端登录未拦截（`auth/service.py` 未展开） | 第一轮未指出 | **C/E**（后端是否拦截未在本次读全，标注【推测】） | 登录后若 `must_change_password` 则强制跳 `/app/profile` 并禁用其他入口，同时确认后端是否已在业务层拦截 |
| **FE-14** | **极低** | 重复 API 封装：`adminAi.listUsageLogs` 与 `adminUsage.listUsageLogs` 同端点，前者为死代码且类型缺 `user_id/conversation_id` | `api/adminAi.ts:136-142` vs `api/adminUsage.ts:78-80` | 第一轮未指出 | **C** | 删除 `adminAi.listUsageLogs` 与 `AiUsageLog/AiUsageLogFilters` |
| **FE-15** | **低** | `tool_call` **合并键仅为 `tool_name`**：同一轮内同名工具并行/重入时，`end` 会错误覆盖前一条 `start`，导致"少显示一次工具调用" | `hooks/useSSEChat.ts:121-135`（`findIndex(item => item.tool_name===t.tool_name && item.phase==='start')`） | 第一轮记录"tool_call 合并显示"为已修复项（`git log` 328a77f 前的 `fix(v1.1): 修复对话双气泡/tool_call合并显示`） | **C（细化）** | 若后端帧可携带 `call_id`，以 `call_id` 合并；否则按"最近一条未闭合 start"匹配（`findLastIndex`） |
| **FE-16** | **信息** | 第一轮管理后端结论"8 页、缺 AI 成本看板/演示重置界面"已过时 | `docs/v1.1-planning/PROJECT_AUDIT.md:90` ↔ `App.tsx:168-169`、`AdminLayout.tsx:33-34`、`AdminAiUsagePage.tsx`、`AdminDemoResetPage.tsx` | 第一轮 #12 | **A** | 汇总报告更新功能表 |
| **FE-17** | **信息** | 第一轮"前端无 Mock 数据/演示数据已标注"整体成立，但**课程表未标注**（见 FE-02） | `evidence/11-project-audit/03_...:34,72` | 第一轮 | **A（整体）/ 局部 D** | 汇总时按"整体成立、1 处例外"表述 |

---

## 八、本域结论

**一致性百分比（计数口径见 §一/§二）**
- **API 路径/方法契约：110/110 = 100%**（零"前端调用但后端无路由/方法不符"）。
- **响应字段严格一致：101/110 ≈ 91.8%**（1 个高severity 展示失效 + 8 个类型声明偏差）。
- **页面功能真实性：24/25 = 96%**（0 个纯静态页；1 个页面链路通但展示字段失效；另 1 处课程表缺演示标注）。
- **模拟数据边界合规：演示数据主体已标注（学生/教师演示台、个人档案、业务通知），1 处例外（个人日程页课程表）。**
- **权限守卫：前端仅为体验层且可绕过，后端 39 个管理端点全部有 `require_roles("ADMIN")` 兜底，无裸奔端点。**

**一句话结论**：本项目不存在"前端假调用/假页面"，110 个前端调用全部命中真实后端路由与真实落库服务；但存在 1 个高严重度字段错名（知识库切片预览失效）、1 处演示课程未标注（个人日程页课程表），以及若干"后端有能力、前端无入口"的功能缝（任务创建/编辑、管理端档案维护与对账、学生/教师薄转发确认、Agent 单体日志），据此**不能用"页面存在"作为功能完成证明**。

---

### 附：本次审计的验证边界（避免越权声明）

- 【未执行】`pytest`、`npm run build`、`tsc --noEmit`、浏览器 E2E、真实模型调用（硬性约束：运行证据由 T1 独占）。
- 【未执行】数据库/Redis 实际状态检查；演示重置的真实删除范围验证。
- 【推测】项已在正文逐条标注（§四.3 影响面、§四.2 真实账号课程为空、§五.2 `process_request` 越权判定、FE-13 后端是否拦截 `must_change_password`）。