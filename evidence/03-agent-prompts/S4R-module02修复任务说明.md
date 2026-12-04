# module-02 修复任务说明（M02-P1~P3，依据 initial-audit-report.md）

- 依据：`docs/quality-audit/module-02/initial-audit-report.md`（190 行，结论：有条件通过）
- 契约：`agent-workspace/api-contract.md`（RFC-001/002/003 已批准）
- 汇报纪律：按 AGENTS.md §5；完成后主控提交纯净修复 Commit（不含 knowledge/service.py）并输出 `fix-record.md` 交 Antigravity 复测

---

## R4-01：后端修复（写集：notices/{router,service}.py、guides/{schemas,service,admin_router}.py、tickets/{schemas,service}.py）

### P1（必修复）
1. **M02-P1-02 权限残留**：`notices/router.py` 的 `PATCH /{notice_id}` 与 `DELETE /{notice_id}` 增加 `Depends(require_roles("TEACHER","ADMIN"))`；`notices/service.py` update/delete 兜底 `if actor.role not in ("TEACHER","ADMIN"): raise ForbiddenError(...)`。
2. **M02-P1-03 撞号 MissingGreenlet**：`tickets/service.py create_request`：
   - 循环外缓存 `requester_id = requester.id`（及所有需要的标量）；
   - 捕获 `IntegrityError` → `rollback()` 后查询库当日最大单号尾号，`redis.set(seq_key, db_max, ex=_SEQ_TTL_SECONDS)` 对齐水位再重试（≤3 次）；
   - 重试循环内不得读取任何 ORM 实例属性（全部用缓存标量）。
3. **M02-P1-04 姓名字段**：`tickets/schemas.py ServiceRequestOut` 增加可选 `requester_name: str | None = None`、`assignee_name: str | None = None`（RFC-003 已登记）；`tickets/service.py` 在详情/列表/创建/指派/处理返回时关联填充 `users.display_name`（批量查询避免 N+1）。

### P2（一并修复）
4. **M02-P2-01 后端**：`guides/schemas.py` 为 `external_link` 增加 `@field_validator` 仅允许 `http://`/`https://`（空串→None）。
5. **M02-P2-02 审计与 IP**：`notices/router.py` 管理员创建通知记录 `NOTICE_CREATE` 审计；`notices/service.py` update/delete 补传 `ip_address`；`notices/router.py`、`guides/admin_router.py`、`tickets/service.py` 的 `request.client.host` 统一改为 `app.common.deps.get_client_ip(request)`。
6. **M02-P2-03 后端**：`tickets/service.py assign_request` 增加终态禁改派（`COMPLETED/REJECTED` → 400）；`admin_list` 搜索补 `description.ilike`；`guides/service.py` 搜索补 `process_content`/`department` ilike。

### P3（顺带）
7. **M02-P3-01**：删除 `notices/service.py:9`、`guides/service.py:7` 过时"service 层不 commit"注释；3 处 DELETE 路由补 `response_model=Envelope`。

**验证**：`python -m compileall`；不得改字段名（除 RFC-003 增补）；不触碰 knowledge/ai_gateway/chat/frontend。

## R4-02：前端修复（写集：frontend/src/api/adminContent.ts、pages/workspace/GuidesFaqPage.tsx、pages/admin/{AdminTicketsPage,AdminNoticesPage}.tsx）

1. **M02-P1-01（P1）**：`adminContent.ts listAll<T>` 改为 `page_size: 100` 循环翻页合并 items（参考 `adminTickets.ts:47-58`），保持后端 `le=100` 不变；
2. **M02-P2-01 前端**：`GuidesFaqPage.tsx` 对 `external_link` 渲染 `<a>` 前加 `/^https?:\/\//i.test(...)` 守卫；
3. **M02-P2-03 前端**：`AdminTicketsPage.tsx` 终态行禁用「指派」按钮；
4. **M02-P3-02**：`AdminNoticesPage.tsx` 过期时间改 `datetime-local`（与 NoticesPage 一致）。

**验证**：`npx --no-install tsc --noEmit` 退出码 0。

## R4-03：测试补充（写集：backend/tests/test_notices_and_guides.py、backend/tests/test_service_requests.py）

1. 学生调用通知 `PATCH/DELETE` → 403；教师发布后被降级为学生再改/删原通知 → 403（M02-P1-02）；
2. Redis 序列重置后连续提交工单冲突自愈（不出 500，单号连续合法）（M02-P1-03）；
3. 工单响应含 `requester_name`/`assignee_name` 且与用户 display_name 一致（M02-P1-04）；
4. 管理列表 `page_size=100` 正常返回（M02-P1-01 后端侧契约）；`external_link` 非法协议被拒（M02-P2-01）。

**红线**：测试必须真实运行并汇报退出码；不得伪造。

---

## 主控（已完成 / 待提交）
- RFC-003 契约登记 ✅（M02-P1-04 向后兼容字段）
- M02-P2-04 语料分类编码对齐 ✅（README 7 类统一小写 snake_case 与 cli.py 种子一致）