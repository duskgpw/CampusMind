# module-02 修复记录（fix-record）

- 修复批次：module-02（阶段 4 校园业务模块）初审问题定向修复
- 修复执行：CodeArts 主控 Agent + 后端 B5 / 前端 D5 / 测试部署 E3
- 修复日期：2026-12-05
- 审查报告：`docs/quality-audit/module-02/initial-audit-report.md`（结论：有条件通过，4×P1 + 4×P2 + 2×P3）
- **修复 Commit：`be2f512`**（14 文件，`git show --stat` 验证零混入 `knowledge/service.py`；完整哈希见 `git log`）
- 归档 Commit：`900907a`（初审报告 + screenshots + RFC-003 契约登记）
- 纯净复跑基线：`be2f512`（`git archive` 导出隔离实跑）

---

## 一、P1 修复（4/4）

| 编号 | 问题 | 修复位置与方式 | 复跑验证 |
|---|---|---|---|
| M02-P1-01 | `adminContent.ts` `page_size=1000` 致后台列表 400 | `adminContent.ts` `listAll<T>` 改 `page_size=100` 循环翻页（上限 50 页，按 total 终止），后端 `le=100` 不变 | ✅（tsc 0；接口侧 `page_size=100` 用例通过） |
| M02-P1-02 | 降级为学生的原教师仍可改/删通知 | `notices/router.py` PATCH/DELETE 加 `Depends(require_roles("TEACHER","ADMIN"))`；`notices/service.py` update/delete 服务层兜底 `ForbiddenError` | ✅ 新增用例 `test_demoted_teacher_cannot_patch_or_delete_own_notice`（旧 TEACHER 令牌 + DB 降级 → 403） |
| M02-P1-03 | 工单撞号 `rollback` 后 `MissingGreenlet` 500 | `tickets/service.py`：循环外缓存 `requester_id` 标量；`IntegrityError→rollback→_max_daily_seq()→redis.set 对齐水位` 后重试 ≤3；循环内不读 ORM 实例 | ✅ 新增用例 `test_request_no_self_heals_after_redis_seq_reset`（Redis 键归零制造撞号 → 自愈连续编号、无 500） |
| M02-P1-04 | `ServiceRequestOut` 缺 `requester_name`/`assignee_name` | RFC-003 向后兼容增补两可选字段；`tickets/service.py _populate_names()` 批量 `User.display_name`（单次 IN 查询，无 N+1）在 detail/list/create/assign/process 填充 | ✅ 新增用例 `test_service_request_includes_requester_and_assignee_names`（张三/李老师一致性） |

## 二、P2 修复（4/4）

| 编号 | 问题 | 修复方式 | 验证 |
|---|---|---|---|
| M02-P2-01 | `external_link` 未限 http(s) 协议（javascript: 注入风险） | 后端 `guides/schemas.py` `_normalize_external_link` validator（空串→None，仅 http/https）；前端 `GuidesFaqPage.tsx` 渲染前 `/^https?:\/\//i` 守卫 | ✅ 新增用例 `test_guide_external_link_protocol_validation`（javascript:/ftp: → 400，https → 200） |
| M02-P2-02 | 管理员创建通知未审计；update/delete 缺 ip_address；3 处 `request.client.host` | `notices/router.py` 记录 `NOTICE_CREATE` 审计；`notices/service.py` 补 ip_address；`notices/router.py`、`guides/admin_router.py`、`tickets/service.py` 统一 `deps.get_client_ip` | ✅ 源码核验 + 相关用例通过 |
| M02-P2-03 | 终态可改派；搜索未含 description/process_content/department | `tickets/service.py assign_request` 终态 → 400；`admin_list` 补 `description.ilike`；`guides/service.py` 补 `process_content`/`department` ilike；前端 `AdminTicketsPage.tsx` 终态行禁用指派按钮 | ✅ 源码核验 + 回归通过 |
| M02-P2-04 | `campus-data/README.md` 分类编码与 `cli.py` 不一致 | README 7 类统一小写 snake_case；**4 类与 `cli.py CATEGORY_SEED` 逐字对齐**（`academic_affairs`/`student_handbook`/`aid_policy`/`life_service`——修正了此前误用的 Agent 键 `campus_life`）；`school_overview`/`colleges`/`service_guide` 3 类为台账扩展，标注于 CM-AI-002 入库前补充种子/映射 | ✅ 人工逐字核对 + 本次独立修正 Commit |

## 三、P3 处理（2/2）

| 编号 | 处理 |
|---|---|
| M02-P3-01 | 删除 `notices/service.py`、`guides/service.py` 过时"service 层不 commit"注释；3 处 DELETE 路由补 `response_model=Envelope` ✅ |
| M02-P3-02 | `AdminNoticesPage.tsx` 过期时间改 `datetime-local`（`toDatetimeLocal` 助手，提交转 ISO，与 NoticesPage 一致）✅ |

## 四、实跑验证记录（基于**纯净 Commit `be2f512`**）

| 验证项 | 命令/方式 | 真实结果 |
|---|---|---|
| 纯度校验 | `git show --name-only be2f512` / `git diff be2f512^ be2f512 -- knowledge/service.py` | ✅ 14 文件；knowledge/service.py 零修改（blob 一致） |
| 阶段 4 两文件 | `pytest tests/test_notices_and_guides.py tests/test_service_requests.py`（`git archive be2f512` 隔离） | ✅ **18 passed，退出码 0**（14.29s，含 6 新增用例全绿） |
| 全量回归 | `pytest tests/`（同上纯净导出） | **60 passed / 1 failed**；唯一失败为阶段 5 `test_knowledge_pipeline.py::test_expired_document_blocked_from_retrieval`（MissingGreenlet，非回归） |
| 前端类型 | `npx --no-install tsc --noEmit` | ✅ 退出码 0 |
| 前端构建 | `npm run build`（tsc && vite build，2018 modules） | ✅ 退出码 0（5.21s，宿主 Node 执行已如实标注） |
| 一致性 | pre-verify（工作区） vs pure-commit（be2f512） | ✅ 两文件均 18 passed，完全一致 |

## 五、复测请求（Antigravity module-02 复测重点）

1. 浏览器真机补测此前被 400 阻塞项：`/admin/notices` 列表展示 + 置顶 + 下架（学生端同步隐藏）+ 恢复；`/admin/guides` 列表展示 + 上下架；
2. `/admin/tickets` 与 `/app/requests` 的提交人/处理人姓名正常展示（非 `—`/`未指派`）；
3. 降级教师改/删原通知 → 403（浏览器或接口实测）；
4. 工单终态行「指派/改派」按钮禁用；过期时间 `datetime-local` 生效；
5. 前端 Toast 成功/失败弹窗复检（回归）。

> 修复清单已完整映射初审报告 §五 全部 P1/P2 问题与 2 项 P3；修复范围与阶段 5（knowledge/ai_gateway/chat）写集正交，无交叉污染。