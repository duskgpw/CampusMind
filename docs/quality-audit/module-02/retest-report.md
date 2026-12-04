# module-02 独立质量复测报告（第二轮）

- 复测对象：Commit `be2f512`（fix: module-02 审查 P1/P2/P3 修复，v0.3.1）；文档提交 `2ec13c8` 为 HEAD
- 依据：《CampusMind 全流程开发操作手册 V1.1》第十章补充.7 / 补充.9 / 补充.10；初审报告 `initial-audit-report.md`（31f36b0）；`fix-record.md` §五
- 复测方：Google Antigravity（独立只读审查，未修改任何项目源码）
- 复测时间：2026-12-05
- 隔离方式：后端以 `git archive be2f512` 导出的纯净快照运行（排除工作区未提交的 `backend/app/modules/knowledge/service.py` 阶段5改动）；`git diff be2f512 -- frontend/` 为空，前端直接使用工作区；独立测试库 `campusmind_m02_retest` / `campusmind_m02_browser`、Redis DB 14，复测结束后已全部删除/清空。

## 一、原始问题修复情况

| 编号 | 问题 | 复测方式 | 结论 |
|---|---|---|---|
| M02-P1-01 | 后台通知/指南列表 page_size=200 触发 400，管理页空白 | 源码（`adminContent.ts` 分页循环 page_size=100）+ 浏览器：`/admin/notices`、`/admin/guides` 加载无错误提示，新建数据均在表格中显示 | 已修复 |
| M02-P1-02 | 降级为学生的原作者仍可 PATCH/DELETE 自己的旧通知 | 源码（router `require_roles` + service 纵深校验）+ 探针：降级后 PATCH/DELETE 均 403 + 用例 `test_demoted_teacher_cannot_patch_or_delete_own_notice` 通过 | 已修复 |
| M02-P1-03 | Redis 序号重置后撞号重试 500（MissingGreenlet） | 源码（rollback → DB 最大序号回填 Redis → 重试，标量缓存 requester_id）+ 探针：重置后重试 200，单号自愈为 `SR-…-0003` + 用例 `test_request_no_self_heals_after_redis_seq_reset` 通过 | 已修复 |
| M02-P1-04 | 工单缺少提交人/处理人姓名，页面显示“—” | 源码（`requester_name`/`assignee_name` + 批量 IN 查询，无 N+1；RFC-003 已登记）+ 探针 True/True + 浏览器：后台“提交人：王同学”“处理人：李老师”，教师端“提交人：王同学”，学生端“处理人：李老师” | 已修复 |
| M02-P2-01 | 指南 external_link 未校验协议 | 后端 schema 校验 + 前端 `^https?://` 守卫 + 用例通过 + 浏览器：`ftp://bad` 被拒（400“参数校验失败”），`https://www.ynufe.edu.cn` 创建成功 | 已修复 |
| M02-P2-02 | 管理员发通知无审计日志；IP 取值不统一 | 探针：带 `X-Forwarded-For: 203.0.113.77` 时审计记录为 `NOTICE_CREATE` / `NOTICE_UPDATE`，IP 均为 203.0.113.77；源码已统一使用 `get_client_ip` | 已修复 |
| M02-P2-03 | 终态工单可被改派；关键词检索字段不全 | 探针：已完成工单再次指派返回 400；工单关键词可检索 description；指南关键词可检索 department、process_content + 浏览器：已完成行“改派”按钮禁用 | 已修复 |
| M02-P2-04 | 语料台账分类编码与 CLI 不一致 | 源码比对 `campus-data/README.md` §二 与 `app/cli.py`，7 个编码一致 | 已修复 |
| M02-P3-01 | 过期 docstring；DELETE 缺 response_model | 源码 + 探针：3 个 DELETE 接口在 OpenAPI 中均引用 `Envelope` | 已修复 |
| M02-P3-02 | 通知过期时间仅精确到日期 | 源码（`datetime-local` + `toISOString()`）+ 浏览器：带未来过期时间的通知发布成功 | 已修复 |

## 二、新发现的问题

本轮未发现 module-02 范围内的新缺陷。观察项（不计缺陷）：

1. **[P3/体验]** 指南新增失败时，错误 Toast 遮挡“保存”按钮，需要先手动关闭才能重试。
2. **[观察]** 管理员登录后默认进入 `/app`，而不是 `/admin`。这是否符合预期，请项目负责人确认（不属于本轮修复范围）。
3. **[说明]** 浏览器环境中第一张工单单号为 `SR-20261205-0002`：原因是隔离 Redis DB14 中残留了先前 pytest 的当日序号。DB 唯一约束和自愈逻辑工作正常，不是缺陷。

## 三、回归测试结果

| 项目 | 结果 |
|---|---|
| 前端 `tsc` + `vite build` | 通过（TSC_EXIT=0，VITE_EXIT=0） |
| 阶段一至阶段四 pytest（security / auth_and_users / notices_and_guides / service_requests） | **41 passed** |
| module-02 专项 18 项 | 18 passed |
| 后端全量 pytest | 60 passed / **1 failed**（见第四节，属知识库模块） |
| m02_probe（P1 探针） | 全部符合预期 |
| P2/P3 探针（审计 IP、检索字段、终态改派、OpenAPI） | 1 passed，全部断言符合 |
| 真实浏览器 E2E（fix-record §五 共 5 项） | 5/5 PASS |

浏览器证据（宿主机可核实的最终截图）：
- `screenshots/retest_student_requests_assignee_name.png`：学生端工单“已完成”，显示“处理人：李老师”和处理结果说明。
- `screenshots/retest_admin_tickets_reassign_disabled.png`：后台已完成工单行的“改派”按钮为禁用状态。该图由浏览器子代理沙箱保存，不在宿主机核实清单内，仅作辅助参考。

## 四、仍然存在的风险

1. **[知识库模块，非 module-02]** 纯净 `be2f512` 上，`tests/test_knowledge_pipeline.py::test_expired_document_blocked_from_retrieval` 失败：`PATCH /api/v1/admin/knowledge/documents/{id}` 序列化 `updated_at` 时抛出 `MissingGreenlet`（`knowledge/admin_router.py:226`），接口返回 500。module-02 本次修复的 14 个文件均未涉及该模块，但这是已提交代码中的真实回归失败，建议在阶段5（工作区 `knowledge/service.py` 改动）中一并修复并补跑全量测试。
2. 本轮未做并发压测；撞号自愈只在“Redis 序号被重置”的场景下验证过。
3. `adminContent.ts` 最多拉取 50 页 × 100 条（共 5000 条），超出后会被静默截断。目前数据量下可接受。

## 五、最终复测结论

**通过。** 初审提出的 4 项 P1、4 项 P2、2 项 P3 共 10 项问题全部 **已修复**，并已通过源码、自动化测试、独立探针和真实浏览器四层验证。module-02 范围内没有引入新的缺陷。

## 六、是否建议项目负责人验收

**建议验收 module-02（be2f512）。** 附带建议：将第四节第 1 条（知识库文档 PATCH 500 / 全量 pytest 1 项失败）作为阶段5的前置修复项登记跟踪；第二节第 1、2 条按 P3/待确认处理。
