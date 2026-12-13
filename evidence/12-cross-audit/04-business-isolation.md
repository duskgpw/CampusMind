# T4 业务完整性与数据隔离独立审计

> 审计角色：第二轮独立交叉审计「业务完整性与数据隔离审计员」
> 审计基线：HEAD `a990364`（v1.1 stage5 已完成）；第一轮基线 `a0bed5e`
> 审计方式：只读源码 + 只读 SQL（`docker exec campusmind-postgres psql -U campusmind -d campusmind`），**未运行 pytest**（由 T1 独占运行证据）、未修改任何源码/配置/数据
> 结论标注：【代码证据】= 直接行号可证；【运行证据】= 本轮只读 SQL/容器状态实测；【推测】= 依赖外部条件、当前不可复现

---

## 范围与基线

- 本轮覆盖模块：`auth` / `users` / `tenants` / `notices` / `guides` / `tickets` / `personal`（含 student/teacher/admin/demo/notification/knowledge/profile/task/schedule）/ `campus_sim` / `audit` / `chat`（会话与业务工具链）/ `alembic/versions` / `backend/tests` 5 个相关测试文件。
- 对照文档：`01 项目需求与PRD/01_最终PRD_v1.1.md`、`02_功能模块表.md`、`04_需求验收标准.md`（H-03/H-04 等）、`docs/v1.1-planning/V1.1_API_DESIGN.md`、`V1.1_ACCEPTANCE_CRITERIA.md`（G-06 越权状态码表、BLK-02/03/05）。
- 第一轮结论复用：`docs/v1.1-planning/PROJECT_AUDIT.md` #1-#3（权限）、#11（模型管理）、#12（管理后台）、#13（任务）、`DATABASE_AUDIT.md`（tenant_id 16/18、messages 无 tenant_id）、`review/V1.1_INDEPENDENT_REVIEW_DIFF.md`、`evidence/11-project-audit/02_全部功能模块清单.md`、`03_前后端接口与数据流盘点.md`。
- 运行侧事实（只读 SQL）：数据库共 37 张业务表 + `alembic_version`；仅 1 个租户 `ynufe`【运行证据】。`users=11`（8 个演示账号 + `admin@ynufe.edu.cn`、`demo@ynufe.edu.cn`、真实注册学生 `2181738503@qq.com`），`personal_profiles=8`（全部 `is_mock_data=true`），`messages=1586` / `conversations=804`、`service_requests=0`、`business_repair_orders=0`、`business_applications=0`、`business_notifications=1`（`is_mock_data=true`）、`notices=0`、`faqs=0`、`service_guides=4`、`sim_classes=2`、`sim_courses=6`、`sim_grades=20`、`business_assignments=2`【运行证据】。

---

## 一、学生业务完整度

评分口径：Request → Router → Service → DB 全链路存在且可写/可读为“完整”；仅写或仅读为“部分”；无链路为“缺失”。

| 模块 | 状态 | 调用链（文件:行号） | 证据 | 缺口 |
|---|---|---|---|---|
| 个人档案（读/本人改） | 部分 | 前端 `PersonalProfilePage.tsx` → `/api/v1/personal/profile`（`profile_router.py:47-66`）→ `ProfileService._load_profile`（`profile_service.py:82-94`，`user_id+tenant_id` 双过滤）→ `personal_profiles`；本人仅可写 `phone_mock/bio`，关键字段 403（`profile_service.py:132-166`） | 【代码证据】本人写白名单与 B-06 顺序正确；【运行证据】真实注册学生 `2181738503@qq.com` 无 `personal_profiles` 行 | **无任何建档链路**：注册（`auth/service.py:61-79`）、管理员建号（`users/service.py:147-158`）、`PersonalProfile` 仅由 `seed_v11_demo` 写入（`models/__init__.py:18-27` 只装配模型；全仓无 `PersonalProfile(` 新建点）→ 真实学生 GET `/personal/profile` 恒 404（`profile_service.py:92-93`），课表/成绩/考试/班级通知全部落空 |
| 课表 / 考试 / 成绩 / 奖学金预检 | 只读完整（数据仅模拟） | `/api/v1/student/schedule|exams|grades|scholarships/eligibility`（`student_router.py:70-116`）→ `CampusSimService`（`campus_sim/service.py:53-132,254-323`）→ `sim_*` 表 | 【代码证据】身份只取 `current_user.id/tenant_id`，无 `user_id` 入参，查询强制 `tenant_id`；【运行证据】仅演示学生有选课/成绩；测试 `test_v11_api_routes.py:134-171` 验证注入 `student_id` 无效 | 新注册学生无档案/选课 → 三接口返回空数组；PRD 边界（`01_最终PRD_v1.1.md:106`“不得声称可实时查询个人成绩/课表”）已用 `is_mock_data=true` + 页面横幅声明（`StudentDemoPage.tsx:19`）缓解，但数据面完全依赖演示种子 |
| 通知（校园公告） | 完整 | 前端 `NoticesPage.tsx` → `GET /api/v1/notices`（`notices/router.py:30-56`）→ `NoticeService.list_published/get_published`（`notices/service.py:49-85`，`tenant_id + PUBLISHED + 未过期`）→ `notices` | 【代码证据】`_base_conditions`（`notices/service.py:263-270`）强制租户；详情不存在/下架统一 404；【运行证据】`notices` 表 0 行 → 真实数据未运营导入 | 数据未就绪（0 行），非代码缺口；置顶/到期下架仅 P1 部分实现（`is_pinned` 仅 ADMIN 可写，`notices/service.py:195-196`） |
| 个人通知（班级通知收件箱） | 完整 | 前端 `PersonalNotificationsPage.tsx` → `/api/v1/personal/notifications*`（`notification_router.py:31-89`）→ `NotificationService`（`notification_service.py:32-128`）→ `business_notification_recipients` | 【代码证据】可见性唯一依据 `recipient_user_id == user_id`（`notification_service.py:40,150-157`），非收件人 404、管理员无代读接口；已读单向写（`:87-114`）；【运行证据】`business_notification_recipients=3`（1 条模拟通知 3 名演示学生） | 真实学生无班级（无档案）→ 永远不在收件范围；`NotificationOut` 无 `is_mock_data` 字段（`notification_service.py:167-177`），前端一律展示“虚拟校园演示数据”横幅（`TeacherDemoPage.tsx:21`） |
| 服务请求（报修/咨询工单） | 完整（提交/查询/处理） | `ServiceRequestsPage.tsx` → `POST/GET /api/v1/service-requests`（`tickets/router.py:29-144`）→ `TicketService`（`tickets/service.py:194-265`）→ `service_requests`；教师被指派列表 + 处理/管理员指派（`tickets/router.py:78-97,121-144`，`tickets/admin_router.py:31-87`） | 【代码证据】详情三重校验 403（`tickets/service.py:83-93`）、处理仅被指派人/ADMIN（`:239-241`）、指派对象限本校 ACTIVE 教师/ADMIN（`:280-288`）、单号唯一索引兜底（`:219-224`）；【运行证据】表 0 行（测试库覆盖，生产未使用） | 前端仅有列表/提交（`frontend/src/api/tickets.ts:14`），并无独立分类入口；`get_current_tenant` 取默认租户而非 token 租户（见 §三） |
| 个人任务 / 日程 | 完整（REST + 确认执行器） | `PersonalTasksPage/PersonalSchedulePage` → `/api/v1/personal/tasks*`、`/schedules*`（`task_router.py:92-297`）→ `PersonalTaskService`/`ScheduleService` → `personal_tasks` / `personal_schedules` | 【代码证据】所有读写强制 `user_id+tenant_id`，非本人 404（`task_service.py:690-706`、`schedule_service.py:410-428`）；状态机白名单（`task_service.py:52-59`）；关联 `task_id` 归属校验（`schedule_service.py:430-437`）；【运行证据】`personal_tasks=3`、`personal_schedules=12`（演示账号） | 无 |
| 个人知识库 | 完整 | `PersonalKnowledgePage.tsx` → `/api/v1/personal/knowledge/documents*`（`knowledge_router.py:70-177`）→ `PersonalKnowledgeService`（`knowledge_service.py:118-289`）→ ARQ `knowledge_tasks.py` → `personal_documents`/`personal_knowledge_chunks`；检索 `PersonalRetriever`（`retriever.py:97-140`，`tenant_id+owner_id` 双过滤） | 【代码证据】owner 404 语义（`knowledge_service.py:118-135`）、配额预检先于读流（`knowledge_router.py:103-108`）、软删（`:240-264`）；【运行证据】`personal_documents=3` | 无 |
| 指南 / FAQ | 完整（读） | `GuidesFaqPage.tsx` → `/api/v1/faqs`、`/guides`、`/guides/{id}`（`guides/router.py:26-65`）→ `FaqService/GuideService`（`guides/service.py:54-77,254-302`）→ `faqs`/`service_guides` | 【代码证据】均强制 `tenant_id + PUBLISHED`（`guides/service.py:60,262`），指南详情非本租户 404（`:280-302,474-478`）；【运行证据】`faqs=0`、`service_guides=4` | FAQ 数据 0 行（未导入），非代码缺口 |
| 报修 / 奖学金申请查询 | **缺失** | API 设计明确要求 `GET /api/v1/student/repair-orders`、`GET /api/v1/student/applications`、`POST /api/v1/student/scholarship-check`（`V1.1_API_DESIGN.md:259-261`），且要求后台 `GET/PATCH /api/v1/admin/repair-orders`（`:318`） | 【代码证据】`student_router.py` 仅 6 个端点（`:70,82,94,106,122,139`），无任何 `GET` 报修/申请；`grep repair-orders` 全后端仅 `student_router.py:139` 一处 POST；`BusinessRepairOrder` 除写入与种子外**无读取查询**（`personal_tools.py:1431-1495`） | **学生提交报修/奖学金后无任何查询、进度、后台派单入口**；BLK-05 要求的“可查到真实状态”只在 DB 层成立，用户侧不可见 |
| 学生业务小结 | — | — | — | 代码级约 **75%**（8/10 模块链路完整，2 个业务域只写不读）；真实账号可用度约 **20%**（无档案导致教务/班级通知两条线对新用户为空） |

---

## 二、教师业务完整度

| 模块 | 状态 | 调用链 | 证据 | 缺口 |
|---|---|---|---|---|
| 教师授课课表 / 班级 | 完整 | `/api/v1/teacher/schedule`、`/classes`（`teacher_router.py:79-100`）→ `CampusSimService.get_teacher_schedule/get_teacher_classes`（`campus_sim/service.py:136-200`）→ `sim_courses`/`sim_classes` | 【代码证据】身份只取 `current_user.id/tenant_id`（`:137-146`）；学生数用 `personal_profiles` 实计（`:162-184`）；测试验证教师互不可见对方班级（`test_v11_api_routes.py:173-196`） | 依赖演示种子；无“他班 403”边界用例（仅有“只看到自己的”正向断言） |
| 教师通知：发布 / 查看本人 | 完整 | 前端 `TeacherDemoPage` → `GET /teacher/notifications`（`teacher_router.py:103-120`）→ `CampusSimService.get_teacher_notifications`（`:202-250`，`sender_id+tenant_id+published`）；发布走确认链 `POST /teacher/notifications`（`teacher_router.py:123-136`）→ `PersonalTaskService.confirm_task` → 执行器 → `publish_class_notice_in_tx`（`personal_tools.py:1305-1400`）写 `business_notifications` + 收件明细 | 【代码证据】发布仅接受 `{task_id, nonce, overrides}`（`teacher_router.py:41-76`），异常 409；草案阶段不写业务表；幂等（`personal_tools.py:1336-1350`）；收件人 = 班级学生（`:834-862`）；测试覆盖“收件人=班级名单”和“学生越权发布 403 且业务表 0 增长”（`test_v11_business_cycles.py:198-286,448-495`） | **班级通知无置顶、无到期、无下架/删除**（`BusinessNotification` 模型无这些列，`campus_sim/models.py:383-428`），PRD M5 的 P1 置顶/到期下架只落在 `notices`（且置顶仅 ADMIN），教师端无对应能力 |
| 教师通知：校园公告发布 / 编辑本人 | 完整 | `POST/PATCH/DELETE /api/v1/notices`（`notices/router.py:59-109`）→ `NoticeService.create/update/delete`（`notices/service.py:151-259`） | 【代码证据】`require_roles("TEACHER","ADMIN")`；教师仅可改本人（`:191-192`），触碰 `status/is_pinned` 400（`:195-196`）；管理员写操作记审计（`:217-235`） | 前端教师侧无“编辑本人公告”入口（`frontend/src/api/notices.ts` 只有 list/create），编辑能力仅管理端页面可用 |
| 工单处理（被指派请求） | 完整 | `GET /service-requests/assigned`（`tickets/router.py:78-97`，`require_roles("TEACHER","ADMIN")`）+ `PATCH /{id}/process`（`:121-144`）→ `TicketService.process_request`（`tickets/service.py:230-265`） | 【代码证据】仅被指派/ADMIN（`:239-241`）、终态不可再流转、完结必须 `resolution_note`（`:241-246`）、审计同事务（`:253-262`） | 无（数据面 0 行） |
| 教师端作业管理 | **缺失** | API 设计要求 `GET /teacher/assignments`、`GET /teacher/assignments/{id}/status`（`V1.1_API_DESIGN.md:267-268`）；仅 AI 工具 `get_class_information` 能查作业/未交统计（`personal_tools.py:695-790`） | 【代码证据】`teacher_router.py` 无 assignments 列表/统计端点；`BusinessAssignment` 仅被读取于工具与提醒前置（`teacher_router.py:147-158`） | 教师无法在页面查看作业与未交名单，只能通过对话触发；作业提醒入口有（`:139-166`），但其前置依赖已存在作业 |
| 教师助手 / 角色业务 | 部分 | 6 个 Agent 按 `allowed_roles` 注册（`chat/agents/seed_agents.py:17-113`：personal_assistant / student_agent / teacher_agent / knowledge_agent / task_planning / business_execution）；工具级 `allowed_roles` 在运行时二次校验（`personal_tools.py:404-455`、`executor.py:268-271`） | 【代码证据】角色校验真实执行，学生执行教师工具得 403 `TOOL_PERMISSION_DENIED`（`test_v11_business_cycles.py:448-495`）；`agent_registry` 按 `tenant_id` 隔离（`registry.py:92-101`，缓存按租户键 `:61`） | 第一轮 #8 遗留：自定义 Agent 无法执行（`_SKILL_BY_AGENT_KEY` 硬编码）、`duty_prompt/tool_whitelist/model_type` 运行期零消费；教师“P1 教学模板”未见实现 |
| 教师业务小结 | — | — | — | 代码级约 **70%**（5/7 链路完整，作业查询类缺失，班级通知管控字段缺失） |

---

## 三、多租户隔离（逐表/逐查询）

### 3.1 表级 tenant_id 覆盖（只读 SQL 实测）

- 37 张表中有 **35 张**含 `tenant_id`（`is_nullable=NO`，均带外键）：`agents*`、`ai_*`、`audit_logs`、`business_*`（6）、`conversations`、`faqs`、`knowledge_*`、`notices`、`personal_*`（8）、`quota_policies`、`role_applications`、`service_guides`、`service_requests`、`sim_*`（5）、`users`【运行证据：information_schema 查询返回 35 行】。
- 例外 2 张：`tenants`（租户根表，以 `id` 为锚点，合理）；**`messages` 无 `tenant_id`**（`chat/models.py:39-65`，仅 `conversation_id` 外键）——与 `DATABASE_AUDIT.md:19,36-39` 一致，本轮确认 V1.1 新增 19 表均已带 `tenant_id`，未沿用该模式（`alembic/versions/0003_*.py` 17 处、`0004_*.py` 30 处 `tenant_id`）。
- 第一轮口径“16/18”在本轮延伸为“17/19 旧+新口径 × 35/36 业务表（不含 tenants）≈97%”。**结论：表级隔离基本到位，唯一结构性缺口仍是 `messages`。**

### 3.2 `messages` 间接归属是否构成真实越权路径

- 代码证据：`Message` 仅 `conversation_id`（`chat/models.py:43-46`）；会话读取先在 `get_owned_conversation` 校验 `conversation.user_id == user.id`（`chat/service.py:97-104`），随后 `list_messages(conversation_id)`（`:120-127`）——消息读取本身**不再校验租户或用户**，依赖上一层。
- 全接口盘点：`messages` 无独立路由，所有读写都经 `/api/v1/conversations/{id}` 且先过归属校验（`chat/router.py:78-172`）【代码证据】。
- 可利用性判定：
  1. **当前单租户 + 用户级归属校验**：A 用户无法通过篡改 `conversation_id` 读取 B 的对话（UUID 猜测 + 归属校验 404），**无可复现越权**【代码证据 + 运行证据：仅 1 租户】。
  2. **多租户部署后**：若有人拿到另一租户合法用户的 `conversation_id`，接口层仍会因 `user_id` 不符 404；真正风险在**数据库层/离线导出/运维 SQL/BI 报表**按 `tenant_id` 扫描时会把 `messages` 全表混在一起，只能二次 JOIN 才能隔离；另任何“按消息表直接分页”的新代码都可跨租户。【推测/结构性】
  3. 补充缺口：`get_owned_conversation` 只比 `user_id`，**不比 `tenant_id`**（`chat/service.py:100-103`），且建会话用 `get_current_tenant`（默认租户）而非用户 token 租户（`chat/router.py:68-70`）。单租户无影响，多租户下会出现“用户归属租户 B、会话落租户 A”的错位。

**结论：不构成当前可利用越权路径（D 类加固项），但属真实架构性隔离弱点，应给 `messages` 补 `tenant_id` 或至少所有消息查询 JOIN `conversations` 并校验租户。**

### 3.3 逐查询租户过滤抽查

| 域 | 强制 tenant 过滤 | 证据 | 判定 |
|---|---|---|---|
| notices | 是 | `notices/service.py:263-270,285-289` | 通过 |
| guides/FAQ | 是 | `guides/service.py:60,262,280-302,474-478` | 通过 |
| tickets | 是（但租户来源是默认租户） | `tickets/service.py:51-62,103-105` + `tickets/router.py:35,59,110,132`（`get_current_tenant`） | 通过 / 来源缺陷 |
| personal 全 8 表 | 是（`user_id` + `tenant_id`） | `task_service.py:287-306,690-706`；`schedule_service.py:155-170,410-428`；`knowledge_service.py:118-159`；`memory_service.py:43-52,169-181`；`notification_service.py:40,150-157`；`campus_sim/service.py` 全方法 | 通过 |
| campus_sim 读写 | 是 | 读：`campus_sim/service.py:60-64,79-83,111-114,143-145,173-181,213-216`；写：`personal_tools.py:464-1495`（每查询均带 `tenant_id`） | 通过 |
| chat 会话 | 仅 `user_id` | `chat/service.py:61-75,100-104` | 部分 |
| agent_registry | 是 | `registry.py:92-101,122-129`；缓存键为 tenant 字符串（`:61`） | 通过 |
| knowledge（公共） | 是 | `knowledge/service.py:45-171`；`knowledge/retriever.py:64` | 通过 |
| 审计日志 | 是 | `audit/router.py:32-45`（`current_user.tenant_id`） | 通过 |
| admin reconcile（写） | **否** | `task_service.py:804-816`（`UPDATE` 只按 `status/updated_at`，无 `tenant_id`），入口 `personal/admin_router.py:83` | **缺陷：ADMIN 可回收/改写他租户 `running` 任务**（多租户下） |

### 3.4 Redis / 注册表 / 知识库键隔离

| 键 | 是否含租户/用户 | 证据 | 判定 |
|---|---|---|---|
| `token_blacklist:{jti}` | jti 全局唯一 | `auth/service.py:118` | 通过 |
| `user_revoked:{user_id}` | 用户 UUID | `users/service.py:286-291` | 通过 |
| `quota_policies:{tenant_id}` | 是 | `quotas/service.py:36-37` | 通过 |
| `service_request_seq:{date}` | **否（全租户共享）** | `tickets/service.py:27,201-205` | **缺陷**：多租户下序列水位共享，单号连续即泄露他租户业务量；DB 兜底查询又是按租户（`:180-184`），跨租户时会出现“号段漂移” |
| `v11:repair_order_no:{date}` | **否** | `personal_tools.py:1421-1427` | 同上 |
| `job_key=sha256(document_id+hash+ver)` | 文档唯一 | `personal/knowledge_tasks.py:41,84-96` | 通过 |
| Agent 列表缓存 `_enabled_cache[tenant_id]` | 是 | `registry.py:61,94-111` | 通过 |

---

## 四、个人数据隔离与越权场景（含 IDOR 验证路径）

### 4.1 归属校验矩阵（请求 → 判定）

| 端点 | 归属键 | 非本人响应 | 证据 |
|---|---|---|---|
| `GET/PATCH /personal/profile` | `user_id+tenant_id` | 404 | `profile_service.py:82-94`；关键字段本人 403（`:137-140`） |
| `GET/PATCH/DELETE /personal/preferences/{id}` | `id+user_id+tenant_id` | 404 | `memory_service.py:104-117` |
| `GET/POST/DELETE /personal/memories/{id}` | `id+user_id+tenant_id` | 404 | `memory_service.py:169-180,183-195` |
| `GET/DELETE /personal/knowledge/documents/{id}` | `id+owner_id+tenant_id+deleted_at IS NULL` | 404 | `knowledge_service.py:118-135` |
| `GET/PATCH/POST /personal/tasks/{id}(/confirm|/cancel)` | `id+user_id+tenant_id` | 404 | `task_service.py:690-706`；执行器再校验一次（`executor.py:365-372`） |
| `PATCH/DELETE /personal/schedules/{id}` | `id+user_id+tenant_id` | 404 | `schedule_service.py:410-428` |
| `GET /personal/notifications/{id}`、`POST .../read` | `recipient_user_id+notification_id` | 404 | `notification_service.py:147-159` |
| `GET /service-requests/{id}` | `tenant_id` +（提交人/被指派人/ADMIN） | 403 | `tickets/service.py:83-93` |
| `GET /conversations/{id}`、`POST .../messages` | `conversation.user_id` | 404 | `chat/service.py:97-104` |
| `POST /teacher/assignments/{id}/reminders` | `tenant_id` + `teacher_id` | 404→403 | `teacher_router.py:147-158` |
| `PATCH /admin/personal-profiles/{user_id}` | ADMIN + `user_id+tenant_id` | 404 | `profile_service.py:205-223`；班级校验本租户（`:225-234`） |

### 4.2 管理员能否读取他人私有数据

- 后端**无**管理员读他人 `personal_documents` / `personal_tasks` / `personal_schedules` / `personal_memories` / `personal_notifications` 的端点；`admin_router` 仅两个端点：档案 PATCH、任务对账（`personal/admin_router.py:59-88`）【代码证据】。
- 管理员唯一的“读他人”能力：`PATCH` 响应回显目标档案全字段（含 `phone_mock/bio/email`，`profile_service.py:249`）、审计日志（仅操作元数据）、`GET /admin/users` 基础账号字段。**均属管理职责范围，未发现越权读私有内容**。
- 需注意：ADMIN 可直接改 `class_id`（`ADMIN_PROFILE_WRITABLE_FIELDS`，`:45-57`），可把学生迁入任意本租户班级 → 间接获得该班通知/班级统计；这是设计赋予的权限，建议在审计详情中保持“字段名 + user_id”（当前已如此，`:239-246`），不要扩值。

### 4.3 IDOR 验证路径（可直接复测）

1. 准备 A、B 两学生（B 有 draft 任务 / 个人文档 / 日程 / 偏好 / 通知）。
2. 用 A 的 token 依次请求 B 的资源 id：
   - `GET /api/v1/personal/tasks/{B_task}` → 期望 404（`test_v11_api_routes.py:332-366` 已覆盖）
   - `POST /api/v1/personal/tasks/{B_task}/confirm`（带 B 的 nonce 或任取）→ 404（同上）
   - `GET /api/v1/personal/knowledge/documents/{B_doc}` → 404（`knowledge_service.py:118-135`；测试仅覆盖本人软删后 404，未覆盖“他人 id”）
   - `PATCH /api/v1/personal/schedules/{B_schedule}` → 404
   - `GET /api/v1/personal/notifications/{B_notification}` → 404（`test_v11_notifications.py:87-107`）
   - `GET /api/v1/service-requests/{B_request}` → 403（`test_service_requests.py:57-65`）
3. 篡改列表过滤参数（`user_id/student_id/teacher_id`）→ 服务端不接收该类参数，结果不变（`test_v11_api_routes.py:146-155`）。
4. 越权工具：A 学生用教师动作 draft → confirm 403 `TOOL_PERMISSION_DENIED`（`test_v11_business_cycles.py:448-495`）。

**结论：REST/工具层个人数据隔离实现质量高（404/403 语义与 G-06 一致），未发现可直接利用的 IDOR；缺口集中在“他人 id 访问个人知识库/日程”缺少自动化用例，以及管理端对账的跨租户写。**（C/D 类）

---

## 五、RBAC 与审计

- **require_roles 覆盖**：全仓 65 处 `require_roles` 调用；所有 `/api/v1/admin/*` 端点均受保护（`knowledge/admin_router.py:32-35`、`chat/agents/admin_agents_router.py:37-40` 采用路由器级 `dependencies=[Depends(require_roles("ADMIN"))]`，因此单端点计数偏低但覆盖完整）【代码证据】。
- 教师/学生端点防护：`/student/*` 与 `/teacher/*` 逐端点 `require_roles`（`student_router.py:74,86,98,110,127,144`；`teacher_router.py:83,95,109,128,145`），跨角色 403 已被测试（`test_v11_api_routes.py:252-261`）。
- **JWT 即时失效链**：`get_current_user` 校验 `token_blacklist:{jti}` 与 `user_revoked:{uid}`（含 iat 对比与 exempt jti，`deps.py:41-57,92-97`），再查 DB 最新 `status/role`（`:99-108`）；禁用（`users/service.py:186-203`）、改角色（`:216-231`）、重置密码（`:234-258`）、改本人密码（`:50-69`）均在提交后写吊销键。
  - **角色变更吊销 JWT**：实测路径 `test_auth_and_users.py:82-100`（旧 token 401）+ `:151-170`（重新登录生效）【代码证据】。
  - **末位管理员保护**：`_count_active_admins` 行锁统计（`users/service.py:261-274`），禁用与降级均拦截（`:188-190,216-218`）；测试 `test_auth_and_users.py:110-118` 同步变更需注意该用例取的是默认租户唯一 ADMIN。
- **审计**：`AuditService.log` 在调用方事务内写入（`audit/service.py:24-45`，租户按 actor 推导）；通知/指南/FAQ/工单/用户/模型/Agent/档案均有写审计；`GET /admin/audit-logs` 仅 ADMIN、按 `current_user.tenant_id`（`audit/router.py:23-57`）。
  - 隐私检查：`detail` 只含字段名/状态/ID（如 `profile_service.py:239-246`、`notices/service.py:225-235`、`tickets/service.py:253-260`），**不写明文密码、不写 `phone_mock`/`bio` 值**；用户重置密码审计仅 `{"must_change_password": true}`（`users/service.py:246-254`）【代码证据】。
  - 缺口（新增）：**演示环境重置（删除业务行）不写审计**，仅 `logger.info`（`personal/demo_router.py:59-64`）；运行库 `audit_logs` 动作集合无 `DEMO_RESET`【运行证据】。**个人数据读取无审计**（无“谁看过谁的文档”记录）。

---

## 六、模拟数据与真实业务边界

1. **业务表默认 `is_mock_data=true`，真实写入不显式置 false（高危）**
   - 模型默认：`SimClass/SimCourse/SimCourseEnrollment/SimExam/SimGrade/BusinessRepairOrder/BusinessNotification/BusinessAssignment/BusinessAssignmentSubmission/BusinessApplication` 全部 `default=True, server_default='true'`（`campus_sim/models.py:59,105,146,174,214,253,296,345,406,484`）。
   - 真实写入路径（confirm 执行器 → `personal_tools.py`）的 `INSERT` **均未传 `is_mock_data`**：报修 `:1458-1476`、班级通知 `:1326-1340`、奖学金申请 `:1539-1556`、学习计划/任务 `:1180-1260`。
   - 后果：真实学生提交的报修、真实教师发布的班级通知、真实奖学金申请在数据库中被永久标记为“模拟数据”；`_purge_demo` 按 `model.is_mock_data IS TRUE` 删除（`seed_data.py:456-499`）→ **一次管理员 `POST /admin/demo-env/reset` 会删除全部真实业务行**（报修/通知/收件明细/申请/作业/成绩/课程/班级）。`demo_router` 本身仅 ADMIN 守卫（`demo_router.py:48-54`），权限正确，但**数据边界错误**。
   - 关联：前端“模拟数据”徽标/横幅对所有业务展示（`StudentDemoPage.tsx:19-36`、`TeacherDemoPage.tsx:21-38`），真实业务也将被标为模拟；`NotificationOut` 无 mock 字段（`notification_service.py:167-177`），无法按行区分。
   - 第一轮结论对照：#12 只指出“缺少模拟校园业务数据管理（报修/演示数据重置）界面”，未发现该“真实写入=mock 标记”缺陷；`DATABASE_AUDIT.md` 未涉及。→ **本轮新增 BIZ-01（高）**。
2. **演示数据是否冒充真实业务**：运行库仅 8 个演示档案、1 条模拟班级通知、20 条模拟成绩，未见把模拟数据标记为官方成绩的文案；Agent 提示词显式要求“个人数据仅来自模拟演示（is_mock_data=true）”（`chat/agents/seed_agents.py:21,37`、`skills/student_agent.py:16`）【代码证据】。**不存在“冒充官方”文案风险，但存在“真实=模拟”反向错标。**
3. **真实业务流程对新用户不可用**：无建档链路 → 新注册学生无档案/班级/选课，班级通知收件人为空；教师发布依赖本人任职班级（`personal_tools.py:884-906`），新教师同样无任职数据。**当前产品形态实质是“8 个演示账号上的模拟业务闭环”。**
4. **demo reset 边界（细节）**：`_demo_user_ids` 以“演示邮箱 + 无档案或档案为 mock”判定（`seed_data.py:431-440`），删除其个人任务/日程前还做外部引用检查（`:443-455`）；但个人任务/日程删除**不看 `is_mock_data`**（`:480-491`），仅按 demo 用户 id。若真实用户使用演示邮箱注册（当前被占用不可注册）或管理员把演示账号当作真实账号使用，则该账号的个人任务/日程会被整体清空——属边界提醒，非主缺陷。

---

## 七、测试真实性

| 测试文件 | 有效覆盖 | 缺口 / 假断言判定 |
|---|---|---|
| `test_v11_business_cycles.py` | 学习计划闭环（任务+日程+审计，`:134-197`）、班级通知收件人=班级名单（`:198-286`）、作业提醒仅 missing/late（`:288-350`）、报修单号/action_type/幂等（`:351-447`）、**学生确认教师动作 403 且三张业务表 0 增长 + 执行记录 DENIED**（`:448-495`） | 断言均为真实 DB 计数与状态，**未发现假断言**；缺口：未断言真实业务行 `is_mock_data=false`（即 BIZ-01 无法被测试发现） |
| `test_v11_api_routes.py` | 学生只读本人教务（注入 `student_id` 无效，`:134-171`）、教师互不可见班级与通知（`:173-219`）、教师端点 403（`:252-261`）、作业提醒 404/403/409（`:264-288`）、跨用户任务 404（`:332-366`）、管理端档案 404/403（`:367-395`） | 有效；缺口：无“跨租户”用例（第二租户下访问第一租户资源），无“他人知识库文档/日程 id”用例 |
| `test_auth_and_users.py` | 注册强制 STUDENT（`:20-25`）、弱密码/重复邮箱、禁用即时吊销（`:62-81`）、角色变更吊销 + 重登（`:82-100,151-170`）、末位管理员不可降级（`:110-118`）、重置临时密码（`:132-149`） | 有效；缺口：**禁用/降级“末位管理员”的并发场景未测**（行锁逻辑靠代码保证）；无 JWT 跨租户拒绝用例（`deps.py:103-105` 未覆盖） |
| `test_service_requests.py` | 单号格式（`:50-56`）、跨用户详情 403（`:57-65`）、指派流转（`:68-83`）、指派对象拒绝学生（`:84-97`）、完结必须说明（`:98-117`）、Redis 序列自愈（`:151-172`） | 有效；缺口：`GET /admin/service-requests` 与教师 assigned 列表的租户过滤未测；Redis 键跨租户共享未测 |
| `test_v11_notifications.py` | 收件人可见性、非收件人 404（详情/已读）、已读单向与幂等、read-all 计数（`:66-175`） | 有效；缺口：教师发布→学生收件端到端（E2E）未串起（business_cycles 只校验 DB 收件行） |
| 其他相关 | `test_v11_personal_task.py`（跨用户 404 依赖 API 路由测试）、`test_v11_personal_knowledge.py`（owner 检索隔离 `:155-205`）、`test_v11_usage_stats.py:192-210`（**唯一真实构造第二租户的隔离测试**） | 说明：跨租户隔离只在 AI 用量统计有测试，**tickets/chat/personal/messages 均无跨租户用例** |

**结论：现有测试不是“假断言”，但存在系统性覆盖盲区——恰好避开本轮三个高危/中危发现（真实写入 mock 标记、无建档链路、跨租户写/ Redis 键共享）。**

---

## 八、问题清单

分类口径（本轮自定义，供交叉汇总）：**A**=代码证据确认的功能性缺陷；**B**=代码+运行证据确认；**C**=设计取舍/文档契约偏差；**D**=当前不可利用但需加固的安全/隔离项；**E**=测试或文档问题。

| ID | 严重度 | 证据（文件:行号） | 第一轮结论 | 类别 | 建议 |
|---|---|---|---|---|---|
| BIZ-01 | **高** | `campus_sim/models.py:59,105,146,174,214,253,296,345,406,484`（默认 true）；`personal_tools.py:1326-1340,1458-1476,1539-1556`（真实写入不置 false）；`seed_data.py:456-499`（按 mock 全删）；`personal/demo_router.py:48-64` | #12 仅提“缺演示数据管理界面”，未发现反向错标 | A+B | 四个真实写入路径显式 `is_mock_data=False`；`_purge_demo` 增加 `AND created_by/demo_user_ids` 或 `mock_data_source='SEED'` 标记；为重置加回归测试 |
| BIZ-02 | **高** | `auth/service.py:61-79`、`users/service.py:147-158`（建号不建档案）；全仓无 `PersonalProfile(` 新建；`profile_service.py:82-94`（无档案 404）；`seed_data.py:645-700`（仅 seed 建档）；【运行证据】`2181738503@qq.com` 无档案 | #1 “暂无个人业务档案初始化创建”（未闭环） | A+B | 注册/建号后自动建档（学生默认无班级、教师默认无课程），或提供管理员建档端点 + 前端引导；补“新用户→课表/通知为空而非 500”的验收用例 |
| BIZ-03 | **中高** | `V1.1_API_DESIGN.md:259-261,265-268,318`；`student_router.py`（仅 6 端点）；`teacher_router.py`（无 assignments 列表/统计） | 第一轮未覆盖 V1.1 新增端点契约核对 | A+C | 补 `GET /student/repair-orders`、`GET /student/applications`、`POST /student/scholarship-check`、`GET /teacher/assignments`、`GET /teacher/assignments/{id}/status`、`GET/PATCH /admin/repair-orders`；或正式修订 API 设计并同步验收标准 |
| BIZ-04 | 中 | `chat/models.py:39-65`（messages 无 tenant_id）；`chat/service.py:97-104`（只比 user_id）；`chat/router.py:68-70`（默认租户建会话）；【运行证据】35/37 表有 tenant_id | `DATABASE_AUDIT.md:19,36-39` 已列“真实隔离弱点”，判“待验证” | D | `messages` 增 `tenant_id` 或消息查询强制 `JOIN conversations AND conversations.tenant_id=:tid`；补跨租户会话用例 |
| BIZ-05 | 中 | `deps.py:60-70`（固定默认租户）；`tickets/router.py:35,59,110,132`、`tickets/admin_router.py:45,74`、`chat/router.py:68`（用默认租户）；`task_service.py:804-816` + `personal/admin_router.py:83`（对账无 tenant 过滤） | `DATABASE_AUDIT.md:82` 提“缺租户选择入口”，未提写隔离 | A+D | 统一以 `current_user.tenant_id` 作为租户来源；`reap_stale_personal_tasks` 增加可选 `tenant_id` 并让管理端按本租户调用 |
| BIZ-06 | 中 | `tickets/service.py:27,201-205`；`personal_tools.py:1421-1427` | 未报 | A+D | Redis 键加租户前缀（`service_request_seq:{tid}:{date}` / `v11:repair_order_no:{tid}:{date}`） |
| BIZ-07 | 中 | `personal/demo_router.py:59-64`（只 logger）；【运行证据】audit_logs 无 `DEMO_RESET`；`personal/admin_router.py:75-88`（对账无审计） | #12 未提审计 | B | 重置与对账写 `AuditService`（含 counts/阈值/操作人/IP），与删除同事务提交 |
| BIZ-08 | 中低 | `campus_sim/models.py:383-428`（班级通知无 `is_pinned/expires_at/status=OFFLINE`）；`notices/service.py:195-196`（置顶仅 ADMIN）；`frontend/src/api/notices.ts` 无教师编辑入口 | #12 提示“缺模拟业务管理界面” | C | 明确 PRD P1 归属：把班级通知置顶/到期/撤回列为 P1 或移除预期；补教师编辑公告 UI |
| BIZ-09 | 低 | 【运行证据】`notices=0`、`faqs=0`、`service_guides=4`；`seed_v11_demo` 不含 notices/faqs（`seed_data.py:504-868`） | #4/#5 已提示知识库/内容运营状态 | B | 部署脚本补通知/FAQ 初始化数据；验收时区分“代码可用”与“内容为空” |
| BIZ-10 | 低 | `audit/service.py:15-45`（无读取审计）；`profile_service.py:239-246`（仅字段名，合规） | #14 只评写审计 | D | 个人敏感读取（他人档案/文档）补审计或至少访问日志；保持不记录值 |
| BIZ-11 | 低 | `seed_data.py:480-491`（demo 用户个人任务/日程删除不看 mock） | 未报 | D | 增加 `is_mock_data` 维度（`personal_tasks/schedules` 无该列 → 可按 `source_type='AGENT'` + demo user 白名单弱化，或文档声明该边界） |
| BIZ-12 | 低（覆盖） | 见 §七：跨租户用例仅 `test_v11_usage_stats.py:192-210`；无“真实写入非 mock”“demo reset 保留真实行”“他人 doc/schedule id”用例 | 第一轮 #3 “个人私有数据权限模型缺失”（V1.1 已补实现，测试未补齐） | E | 增 3 类回归：真实写入 `is_mock_data=false`、demo reset 后真实行存活、跨租户 404/403 |

---

## 九、本域结论

- **业务完整度**：学生端 **≈75%**（10 个业务域中 8 条链路 Request→Router→Service→DB 完整，报修/奖学金“只写不读”）；教师端 **≈70%**（作业查询类端点缺失、班级通知无置顶/下架）；**真实账号可用度仅 ≈20%**（无建档链路，教务与班级通知对新用户为空）。
- **隔离与越权**：个人数据隔离实现质量高（`user_id+owner_id+tenant_id` 三重过滤、404/403 语义与 G-06 一致，未发现可直接利用 IDOR）；表级 tenant_id 覆盖 35/37（`tenants` 合理、`messages` 缺失），**最严重隔离问题是 `messages` 无租户列 + `get_current_tenant` 固定默认租户 + 管理员对账跨租户写**，均属结构性（当前单租户不可利用）。
- **模拟数据边界**：**最严重问题为 BIZ-01——真实业务写入默认 `is_mock_data=true`，被 `demo-env/reset` 视为演示数据整批删除，且全站以“模拟数据”展示真实业务**；这同时否定了“真实业务数据”的可信度与可运营性。
- **RBAC**：`require_roles` 全端点覆盖（65 处 + 路由器级依赖）、末位管理员行锁保护、禁用/改角色/改密即时吊销 JWT，均有代码与测试支撑，**判定真实可用**。
- **测试真实性**：相关 5 个测试文件断言真实（无假断言），但系统性避开 BIZ-01/02/05/06 四类盲区，跨租户用例仅 1 处。

**一句话：RBAC 与个人数据隔离“真做且做得对”，但学生/教师业务目前只是 8 个演示账号上的模拟闭环（新用户无档案、报修/奖学金无回读、作业管理缺端点），并且真实业务行被默认标注为模拟数据、可被演示重置整批删除——这是本域最需要立即修复的高危问题。**