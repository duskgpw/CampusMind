# CampusMind 模块独立质量审查报告（module-02：阶段 4 校园业务模块）

## 一、审查基本信息

- **审查模块名称**：`module-02`——阶段 4 校园业务模块（`CM-BIZ-001`、`CM-BIZ-002`、`CM-BIZ-003`、`CM-BIZ-004` + `S4-04` 公开语料台账 + `NEW-P2-01` Toast 修复）
- **审查工具与角色**：Google Antigravity（独立软件质量审查专家，只读审查模式）
- **审查时间**：2026-12-05 03:15（Asia/Shanghai）
- **审查代码版本及 Commit ID**：
  - 分支：`main`
  - 审查目标代码提交：**`31f36b00e2779a8f2e712e1da0da3b05853d7606`**（`31f36b0`，恰含 7 文件，经核验零混入工作区未提交的阶段 5 `knowledge/service.py`）
  - 配套文档提交：`c9e26f9`（`development-summary.md` 与《阶段 4 模块自测报告》）
- **对照依据**：
  - 《CampusMind 全流程开发操作手册 v1.1》第八章（§8.1~§8.7 第四阶段验收）及第十章补充（独立 AI 质量审查机制）
  - 《最终 PRD v1.1（冻结版）》、`documentation/API_SPECIFICATION.md` §5/§6/§7.3、`agent-workspace/api-contract.md`（含已批准 RFC-001、RFC-002）
  - `docs/quality-audit/module-02/development-summary.md`、`evidence/08-testing-reports/阶段4_模块自测报告.md`

---

## 二、审查范围

1. **后端业务模块（`CM-BIZ-001` / `CM-BIZ-002`）**：
   - 通知公告：`backend/app/modules/notices/{models,schemas,service,router,admin_router}.py`
   - 常见问题与办事指南：`backend/app/modules/guides/{models,schemas,service,router,admin_router}.py`
   - 校园服务请求：`backend/app/modules/tickets/{models,schemas,service,router,admin_router}.py`
2. **前端工作台与管理后台页面（`CM-BIZ-003` / `CM-BIZ-004` + Toast 修复）**：
   - API 层：`frontend/src/api/{notices,guides,tickets,adminContent,adminTickets}.ts`
   - 师生工作台：`frontend/src/pages/workspace/{DashboardPage,NoticesPage,GuidesFaqPage,ServiceRequestsPage}.tsx`
   - 管理后台：`frontend/src/pages/admin/{AdminNoticesPage,AdminGuidesPage,AdminTicketsPage}.tsx`
   - 全局组件：`frontend/src/components/ui/toast.tsx`
3. **校园公开语料台账与自动化测试**：
   - `campus-data/README.md`
   - `backend/tests/test_notices_and_guides.py`、`backend/tests/test_service_requests.py`

---

## 三、审查环境与代码版本

- **隔离验证策略**：检测到工作区存在阶段 5 未提交修改 `M backend/app/modules/knowledge/service.py`，本次审查通过 `git archive 31f36b0` 将纯净目标版本导出至独立临时目录进行容器测试与真机联调，测试完成后已清理临时容器 `campusmind-m02-api` 与临时数据库 `campusmind_m02_pytest` / `campusmind_m02_e2e`。
- **审查方法**：源码契约与权限状态机逐行审查 + 阶段 4 `pytest` 回归 + 针对性边界条件/异常注入脚本实测 + `tsc --noEmit` 检查 + 真实浏览器端到端四角色/四阶段实测（管理员内容治理 → 学生浏览/追问/提单 → 管理员指派 → 教师结单 → 学生复查）。

---

## 四、总体审查结论

- **审查结论**：**有条件通过（未发现 P0 系统崩溃问题，但检出 4 项 P1 功能/权限/契约缺陷，必须完成定向修复并通过复测后方可正式验收）**
- **已验证达标的亮点**：
  1. **`NEW-P2-01` 全局 Toast 修复真机确认通过**：错误密码登录、新增用户/通知/FAQ/指南、工单提交/指派/完结及参数报错 Toast 均在屏幕右下角清晰渲染；
  2. **RFC-001 / RFC-002 落地规范**：主路径写操作已统一为单次 `commit`，只读方法无冗余 `commit`，`list_*_for_ai` 均只读且具备 `[1, 50]` `limit` 夹取；
  3. **师生工作台体验闭环良好**：首页聚合、通知 Markdown 安全渲染、FAQ 折叠、办事指南“就此事项向 AI 提问”带 `q` 与 `guide_context_id` 跳转、服务请求黄色免责横幅展示、教师处理终态强制填写 `resolution_note` 均经真机验证通过；
  4. **`campus-data/README.md` 合规**：登记 20 份云南财经大学公开权威来源，严守不含个人隐私与内部未公开数据红线。
- **阻碍直接验收的 4 项 P1 问题**：
  1. **后台通知管控页与 FAQ/指南管理页列表全挂（HTTP 400）**：前端 `adminContent.ts` 硬编码 `page_size: 1000`，超出后端 `Query(..., le=100)` 上限，导致 `/admin/notices` 与 `/admin/guides` 打开即报 400，无法查看列表，也无法执行编辑、置顶、下架、恢复、删除；
  2. **降级用户权限残留漏洞**：`PATCH/DELETE /api/v1/notices/{id}` 缺少 `require_roles("TEACHER", "ADMIN")`，原教师被降级为 `STUDENT` 后仍能修改和删除校级公告；
  3. **工单单号冲突重试 `MissingGreenlet` 500 崩溃**：`TicketService.create_request` 在 `IntegrityError` `rollback()` 后再次读取已过期的 `requester.id`，实测直接触发 HTTP 500；
  4. **工单列表/详情缺失 `requester_name` 与 `assignee_name`**：导致后台与师生端共 7 处提交人/处理人显示为 `—` 或 `未指派`。

---

## 五、问题清单

| 编号 | 等级 | 归属任务 | 问题简述 | 文件路径与位置 |
|---|---|---|---|---|
| **M02-P1-01** | **P1** | CM-BIZ-004 | `adminContent.ts` 请求 `page_size=1000` 超出后端 `le=100`，导致 `/admin/notices` 与 `/admin/guides` 列表加载恒报 HTTP 400，阻塞后台编辑/置顶/上下架/删除 | `frontend/src/api/adminContent.ts:14-17`；关联 `notices/admin_router.py:31`、`guides/admin_router.py:46,110` |
| **M02-P1-02** | **P1** | CM-BIZ-001 | `PATCH/DELETE /api/v1/notices/{id}` 未加 `TEACHER/ADMIN` 角色守卫，教师被降级为 `STUDENT` 后仍能篡改和删除历史校级通知（实测返回 200） | `backend/app/modules/notices/router.py:78-109`；`notices/service.py:176-178,229-231` |
| **M02-P1-03** | **P1** | CM-BIZ-002 | `TicketService.create_request` 单号冲突 `rollback()` 后第 2 次循环读取过期 ORM 属性 `requester.id` 必抛 `MissingGreenlet`（HTTP 500），且 Redis 重置后 3 次重试不足以跨过历史单号 | `backend/app/modules/tickets/service.py:155-184` |
| **M02-P1-04** | **P1** | CM-BIZ-002 / 003 / 004 | `ServiceRequestOut` 未返回 `requester_name` 与 `assignee_name`，导致 `/admin/tickets` 提交人/处理人列恒为 `—`、抽屉恒显 `未指派`、师生端不显示处理人/提交人姓名 | `backend/app/modules/tickets/schemas.py:31-48`、`tickets/service.py:68-151`；前端 `AdminTicketsPage.tsx:331-345,459-467`、`ServiceRequestsPage.tsx:308,510` |
| **M02-P2-01** | **P2** | CM-BIZ-001 / 003 | 办事指南 `external_link` 前后端均未限制 `http(s)://` 协议，`GuidesFaqPage.tsx` 直接绑定 `<a href>` 存在 `javascript:` 协议注入风险 | `frontend/src/pages/workspace/GuidesFaqPage.tsx:240-248`；`backend/app/modules/guides/schemas.py:46,59` |
| **M02-P2-02** | **P2** | CM-BIZ-001 / 002 | 管理员发布通知未记录 `NOTICE_CREATE` 审计；通知更新/删除未将 `ip_address` 传入 `audit.log`；`notices`/`guides`/`tickets` 仍直接取 `request.client.host` 未复用 `deps.get_client_ip` | `notices/router.py:29-30,70-71`、`notices/service.py:152-172,210-220,233-239`、`guides/admin_router.py:35-36`、`tickets/service.py:34-35` |
| **M02-P2-03** | **P2** | CM-BIZ-001 / 002 / 004 | 已完结/已驳回工单未禁止再次 `/assign` 改派；工单后台搜索未匹配 `description`（与输入框提示不符）；办事指南搜索仅匹配 `title`/`summary` 未匹配 `process_content`/`department` | `tickets/service.py:147,222-263`、`AdminTicketsPage.tsx:284,343`、`guides/service.py:301,466` |
| **M02-P2-04** | **P2** | S4-04 | `campus-data/README.md` 7 类大写分类编码（如 `ACADEMIC_AFFAIRS`、`FINANCIAL_AID`）与 `cli.py` 4 类小写种子编码（`academic_affairs`、`aid_policy`）不一致 | `campus-data/README.md:21-30` vs `backend/app/cli.py:36-41` |
| **M02-P3-01** | **P3** | 代码规范 | `notices/service.py:9`、`guides/service.py:7` 残留过时的 `"service 层不 commit"` 注释；3 处 `DELETE` 路由漏写 `response_model=Envelope` | `notices/service.py:9`、`guides/service.py:7`、`notices/router.py:98`、`guides/admin_router.py:90,154` |
| **M02-P3-02** | **P3** | 体验细节 | `AdminNoticesPage.tsx:343` 过期时间使用 `<Input type="date">`，纯日期串按 UTC `00:00`（北京时间早 8 点）生效，与 `NoticesPage.tsx` 的 `datetime-local` 不一致 | `frontend/src/pages/admin/AdminNoticesPage.tsx:108,125,343` |

---

## 六、P0 / P1 / P2 / P3 问题分类统计

- **P0（严重阻断）**：**0 项**
- **P1（高优先级，功能不可用 / 权限绕过 / 500 崩溃 / 契约断裂）**：**4 项**（`M02-P1-01` ~ `M02-P1-04`）
- **P2（一般问题，安全协议校验 / 审计与检索完善 / 种子对齐）**：**4 项**（`M02-P2-01` ~ `M02-P2-04`）
- **P3（优化建议）**：**2 项**（`M02-P3-01` ~ `M02-P3-02`）

---

## 七、具体问题及修复建议

### 1. [M02-P1-01] 管理后台通知与 FAQ/指南页 `page_size=1000` 触发 HTTP 400（P1）
- **文件及位置**：`frontend/src/api/adminContent.ts` 第 14–18 行
- **代码证据**：
  ```ts
  function listAll<T>(path: string): Promise<T[]> {
    return request<unknown>(path, { params: { page: 1, page_size: 1000 } }).then((data) =>
      asList<T>(data),
    );
  }
  ```
- **原因**：后端 `admin_notices_router` 与 `admin_guides_router` 均限制 `page_size: int = Query(default=20, ge=1, le=100)`，传入 `1000` 直接触发 FastAPI `RequestValidationError`（HTTP 400 `VALIDATION_ERROR`）。
- **影响**：管理员进入 `/admin/notices` 与 `/admin/guides` 时列表全部加载失败为空表，无法对任何通知、FAQ、办事指南进行编辑、置顶、下架、恢复或删除。
- **修复建议**：保持后端 `le=100` 冻结约束不变，将 `adminContent.ts` 的 `listAll<T>` 改为按 `page_size: 100` 循环分页拉取并合并 `items`（参考 `adminTickets.ts` 第 47–58 行实现），并补充前后端集成测试覆盖 `page_size=100`。

### 2. [M02-P1-02] 通知编辑/删除缺少角色守卫，被降级为学生的原教师仍可篡改/删除公告（P1）
- **文件及位置**：`backend/app/modules/notices/router.py` 第 78–109 行；`backend/app/modules/notices/service.py` 第 176–178、229–231 行
- **实测证据**：容器内实测创建 `TEACHER` 发布通知后，由管理员将其角色变更为 `STUDENT`，该用户重新登录拿到 `STUDENT` 令牌后调用 `PATCH /api/v1/notices/{id}` 与 `DELETE /api/v1/notices/{id}` 均返回 **`200 OK`**。
- **原因**：`update_notice` 与 `delete_notice` 未挂载 `require_roles("TEACHER", "ADMIN")`，`service` 层仅校验了 `author_id == actor.id` 而未校验当前角色仍具备发布者资格。
- **修复建议**：在 `notices/router.py` 的 `PATCH "/{notice_id}"` 与 `DELETE "/{notice_id}"` 增加 `_publisher_guard: object = Depends(require_roles("TEACHER", "ADMIN"))`（`service.py` 同步兜底校验 `if actor.role not in ("TEACHER", "ADMIN"): raise ForbiddenError(...)`），并在 `test_notices_and_guides.py` 新增“学生调用 PATCH/DELETE 403 及教师降级后改删原通知 403”单测。

### 3. [M02-P1-03] 服务请求单号冲突重试触发 `MissingGreenlet` 500 崩溃（P1）
- **文件及位置**：`backend/app/modules/tickets/service.py` 第 155–184 行
- **实测证据**：提交首张工单 `SR-20261205-0001` 后模拟 Redis 序列键丢失（如 Redis 重启或库恢复），再次提交工单时，第 1 次 `commit()` 触发 `IntegrityError` 并执行 `await self.session.rollback()`，第 2 次循环在 `requester_id=requester.id` 处直接抛出 `sqlalchemy.exc.MissingGreenlet` 导致 **HTTP 500**。
- **原因**：SQLAlchemy `AsyncSession.rollback()` 会无条件使当前 session 内所有 ORM 实例（包括鉴权依赖加载的 `requester: User`）过期，同步读取属性即触发 `MissingGreenlet`；且若库内当日已有 ≥4 单，仅 `incr` 3 次仍会失败。
- **修复建议**：
  1. 在 `for` 循环外预先缓存标量 `requester_id = requester.id`；
  2. 捕获 `IntegrityError` 并 `rollback()` 后，查询数据库当日最大 `request_no` 尾号（如 `SELECT max(request_no) FROM service_requests WHERE request_no LIKE 'SR-YYYYMMDD-%'`），通过 `redis.set(seq_key, db_max_seq, ex=_SEQ_TTL_SECONDS)` 对齐 Redis 水位后再执行下一次 `incr` 重试；
  3. 在 `test_service_requests.py` 增加 Redis 序列重置后的冲突自愈单测。

### 4. [M02-P1-04] 服务请求未返回 `requester_name` 与 `assignee_name` 致前端多处展示缺失（P1）
- **文件及位置**：`backend/app/modules/tickets/schemas.py:31-48`、`backend/app/modules/tickets/service.py`；前端 `AdminTicketsPage.tsx`、`ServiceRequestsPage.tsx`
- **原因**：后端 `ServiceRequestOut` 仅输出 `requester_id` 与 `assignee_id` UUID，未关联查询用户姓名，而前端管理页和工作台全部读取 `requester_name` 与 `assignee_name`。
- **影响**：真机实测 `/admin/tickets` 的“提交人”列、“处理人”列恒为 `—`，指派张老师后详情抽屉仍显示 `未指派`，按钮仍显示 `指派`；学生端“我的请求”不显示处理老师姓名，教师端“待我处理”不显示提交学生姓名。
- **修复建议**：走小型向后兼容契约增补（类似 `AuditLogOut.actor_name`），在 `ServiceRequestOut` 增加可选字段 `requester_name: str | None = None` 与 `assignee_name: str | None = None`，由 `TicketService` 在详情、列表及创建/指派/处理返回时批量/关联填充对应用户的 `display_name`，同步登记 `api-contract.md`。

### 5. [M02-P2-01 ~ M02-P2-04] 一般问题修复建议
- **M02-P2-01（`external_link` 安全校验）**：在 `GuideCreate`/`GuideUpdate` 增加 `@field_validator("external_link")` 强制仅允许 `http://` 或 `https://` URL（空串转 `None`）；前端 `GuidesFaqPage.tsx:240` 增加 `/^https?:\/\//i.test(selected.external_link)` 守卫。
- **M02-P2-02（审计与真实 IP）**：`notices/router.py` 在管理员调用 `create_notice` 时传入 `AuditService` 记录 `NOTICE_CREATE`；`NoticeService.update/delete` 补传 `ip_address=ip_address`；将 `notices/router.py`、`guides/admin_router.py`、`tickets/service.py` 中的 `request.client.host` 统一替换为 `app.common.deps.get_client_ip(request)`。
- **M02-P2-03（工单终态禁改派与搜索补齐）**：`TicketService.assign_request` 增加 `if req.status in _TERMINAL_STATUSES: raise BadRequestError("已完结或已驳回的请求不可改派")`（前端 `AdminTicketsPage.tsx:343` 同步禁用终态行的指派按钮）；`TicketService.admin_list` 搜索条件补入 `ServiceRequest.description.ilike(kw)`；`GuideService` 搜索条件补入 `ServiceGuide.process_content.ilike(like)` 与 `ServiceGuide.department.ilike(like)`。
- **M02-P2-04（语料分类编码对齐）**：统一 `campus-data/README.md` 与 `backend/app/cli.py` `CATEGORY_SEED` 的分类编码约定（可在阶段 5 `CM-AI-002` 前完成）。

---

## 八、功能测试结果（含 `development-summary.md` §三 六项重点核复）

| 检查项 | 验证方式 | 结果 | 说明 |
|---|---|---|---|
| 1. `NEW-P2-01` Toast 弹窗修复（成功/报错） | 浏览器真机实测 | ✅ **通过** | 401 登录失败、400 参数失败、201/200 新增/提交/指派/完结均弹出可见 Toast |
| 2. RFC-001 默认值兜底与前端必填校验 | Pytest + 源码 + 浏览器 | ✅ **通过** | 后端缺省填充默认值，前端表单提交维持必填拦截 |
| 3. RFC-002 读写事务语义 | 静态审查 + 实测 | ⚠️ **部分通过** | 主路径统一单次 `commit` 且只读无 `commit`；但 `tickets` 冲突 `rollback` 分支触发 `MissingGreenlet`（`M02-P1-03`） |
| 4. `list_*_for_ai` 只读与 `limit` 夹取 | 源码审查 | ✅ **通过** | 三处方法均无 `commit`，且均执行 `max(1, min(limit, 50))` |
| 5. 阶段 4 后端单元/集成测试（12 项） | 容器纯净 `31f36b0` 实跑 | ✅ **通过** | `12 passed in 16.14s`（退出码 0） |
| 6. 权限与异常注入补充探测（4 项） | 独立探测脚本实跑 | ❌ **检出缺陷** | 检出降级学生改删通知 200（`M02-P1-02`）、工单冲突重试 500（`M02-P1-03`）、工单缺姓名字段（`M02-P1-04`） |
| 7. 前端 `tsc --noEmit` 类型检查 | 宿主 Node 实跑 | ✅ **通过** | `TSC_EXIT=0` |
| 8. 浏览器端到端（通知/FAQ/指南追问/工单闭环） | 浏览器真机实测 | ❌ **部分阻塞** | 师生端浏览、向 AI 提问跳转、工单“提交→指派→教师完结→学生复查”全通（见截图 `screenshots/audit_step4_student_ticket_completed.png`）；但后台 `/admin/notices` 与 `/admin/guides` 列表报 400（`M02-P1-01`） |
| 9. `campus-data/README.md` 公开语料合规性 | 人工逐条核查 | ✅ **通过** | 20 条均为公开权威来源，无隐私/内部数据（分类编码待与 `cli.py` 对齐，`M02-P2-04`） |

---

## 九、安全审查结果

- **正面项**：通知正文、FAQ 答案与办事指南流程均通过 `SafeMarkdown`（`rehype-sanitize`）安全渲染；跨用户查看他人服务请求严格返回 403；学生直接调用 `POST /api/v1/notices` 严格返回 403；语料台账明确排除内部数据与个人信息。
- **待修复安全项**：
  1. 原教师降级为学生后仍持有旧通知修改/删除权限（`M02-P1-02`，必须修复）；
  2. 办事指南 `external_link` 未限制 `http(s)://` 协议（`M02-P2-01`，建议一并修复）；
  3. 通知模块管理员写操作审计遗漏 `NOTICE_CREATE` 与 `ip_address`（`M02-P2-02`）。

---

## 十、尚未验证的内容（如实声明）

1. **管理后台通知的页面级“置顶 / 下架 / 恢复 / 删除”及 FAQ/指南的页面级“编辑 / 上下架 / 删除”点击交互**：因被 `M02-P1-01`（列表加载 `page_size=1000` 返回 HTTP 400 导致空表）直接阻塞，未能在浏览器 UI 点击完成（后端接口层已由 `pytest` 验证，待 `M02-P1-01` 修复后在复测中补测浏览器点击全流程）；
2. **办事指南“就此事项向 AI 提问”跳转后的真实大模型流式回答**：浏览器已验证路由精确携带 `q` 与 `guide_context_id` 进入指南追问模式，因阶段 4 未配置上游模型按预期返回 `503 AI_PROVIDER_UNAVAILABLE`，真实 RAG/模型回答属阶段 5 验证范围；
3. **`campus-data/` 20 份公开文档的实际网页抓取下载与入库切片**：当前交付物为来源登记台账（全部状态为`待采集`），实际采集入库属后续知识库数据灌装任务。

---

## 十一、是否建议进入下一开发阶段

- **结论**：**暂不建议验收关闭 `module-02`；必须在推进阶段 5 编码合并前先修复本报告的 4 项 P1 问题（建议同步修复 `M02-P2-01` ~ `M02-P2-03`）并完成复测。**
- **说明**：上述修复集中在 `adminContent.ts`、`notices/{router,service}.py`、`tickets/{schemas,service}.py` 与 `guides/{schemas,service}.py`，改动边界清晰且工作量小（均与阶段 5 `knowledge`/`ai_gateway`/`chat` 写集正交）。

---

## 十二、复测要求

1. CodeArts 按 P1 → P2 优先级完成修复，补齐对应 `pytest` 回归用例（`page_size=100`、降级学生改删通知 403、工单冲突自愈、工单返回 `requester_name`/`assignee_name`），提交纯净新 Commit 并输出 `docs/quality-audit/module-02/fix-record.md`；
2. Antigravity 执行 `module-02` 独立复测，重点在浏览器真机补跑此前被 400 阻塞的 **`/admin/notices` 列表展示 + 置顶 + 下架（学生端同步隐藏）+ 恢复**、**`/admin/guides` 列表展示 + 上下架**，以及 **`/admin/tickets` 与 `/app/requests` 提交人/处理人姓名正常展示**。

---

### 附：面向项目负责人的四项明确回答

1. **当前模块是否可以验收？**
   **暂不可验收**（审查结论：有条件通过——需先完成修复并复测）。
2. **是否必须先修复问题？**
   **是，必须先修复 4 项 P1 问题**（尤其是后台通知与 FAQ/指南管理列表 400 不可用、降级角色权限残留、工单撞号重试 500、工单提交人/处理人姓名缺失），建议一并处理 `M02-P2-01` ~ `M02-P2-03`。
3. **哪些问题最紧急？**
   ① **`M02-P1-01`**：`adminContent.ts` `page_size=1000` 导致 `/admin/notices` 与 `/admin/guides` 管理列表全挂 400；
   ② **`M02-P1-02`**：`notices/router.py` `PATCH/DELETE` 缺 `TEACHER/ADMIN` 角色守卫导致降级学生仍可改删校级通知；
   ③ **`M02-P1-03`**：`tickets/service.py` 单号冲突 `rollback` 后读取过期 `requester.id` 抛 `MissingGreenlet` 500；
   ④ **`M02-P1-04`**：`ServiceRequestOut` 补齐 `requester_name` / `assignee_name` 恢复前后端展示闭环。
4. **是否存在可能影响整个 CampusMind 项目的架构性问题？**
   无架构级方向错误；但 **`AsyncSession.rollback()` 后 ORM 对象过期引发 `MissingGreenlet`**（同类问题也出现在阶段 5 待修的 `knowledge` 模块 `commit()` 后访问 `server_default`/`onupdate` 字段）属于 SQLAlchemy 2.0 异步会话的共性陷阱，建议主控 Agent 提醒后端与 AI 核心 Agent 在阶段 5 编码时统一防范（在 `rollback` 前缓存主键标量，或在 `commit` 后需读服务端更新列时显式 `refresh`）。
