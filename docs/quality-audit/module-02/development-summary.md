# module-02 模块开发总结（阶段 4：校园业务模块）

- 审查批次：module-02（CM-BIZ-001~004）
- 提交时间：2026-12-05
- 开发平台：华为云码道 CodeArts（主控 + 后端 B4/I2 + 前端 D4 + 测试部署 E3）
- 纯净提交版本：**`31f36b0`**（7 文件，`git show --stat` 验证零混入 knowledge/service.py）
- 审查状态：⏳ 待 Antigravity 独立审查（提示词见手册 V1.1 补充.5）

## 一、本批次变更清单（31f36b0）

| 文件 | 变更 | 任务 |
|---|---|---|
| `backend/app/modules/notices/schemas.py` | RFC-001：`category` 默认 `"综合通知"` | S4-01 |
| `backend/app/modules/notices/service.py` | 写操作 RFC-002 合规 + 新增 `list_published_for_ai()`（AI 只读查询） | S4-01 |
| `backend/app/modules/guides/schemas.py` | RFC-001：`category`/`target_roles` 默认值 | S4-01 |
| `backend/app/modules/guides/service.py` | **删除 `get_published()` 冗余 commit**（RFC-002）+ 新增 `FaqService.list_for_ai()`/`GuideService.list_for_ai()` | S4-01 |
| `backend/app/modules/tickets/service.py` | `process`/`assign` 补审计 `flush`（严格对齐 RFC-002，2 行） | S4-02 |
| `frontend/src/components/ui/toast.tsx` | **NEW-P2-01 修复**：新对象引用赋值 + `useEffect([])`，恢复全站 Toast | S4-03 |
| `campus-data/README.md` | 云南财经大学公开语料来源台账（20 条 ≥15，仅公开数据） | S4-04 |

## 二、实跑结果（基于纯净 Commit 31f36b0，Antigravity 可独立复现）

| 验证项 | 命令/方式 | 真实结果 |
|---|---|---|
| 纯度校验 | `git show --stat 31f36b0` | ✅ 恰 7 文件，零混入 `knowledge/service.py` |
| 阶段 4 范围 | `pytest tests/test_notices_and_guides.py tests/test_service_requests.py` | ✅ **12 passed，退出码 0** |
| 全量回归 | `pytest tests/`（`git archive 31f36b0` 导出纯净源码） | **54 passed / 1 failed**（唯一失败 `test_knowledge_pipeline.py::test_expired_document_blocked_from_retrieval`，属阶段 5 knowledge `MissingGreenlet`，符合预期并保留） |
| 前端类型 | `npx --no-install tsc --noEmit` | ✅ 退出码 0 |
| 前端构建 | `npm run build`（tsc && vite build，2018 modules） | ✅ 退出码 0（built in 4.39s） |

> 覆盖验证：学生发布通知 403 / 教师改他人通知 403 / 跨用户工单 403 / 指派仅 ACTIVE 教师（含拒绝学生负向）/ 终态强制 `resolution_note` / 单号 `SR-YYYYMMDD-XXXX` 规则 / 只读与写入事务一致性（RFC-002）。
> 如实声明：前端构建在宿主 Node 执行（Windows node_modules 与 Linux 容器不兼容）；未做真实 LLM 上游联调（阶段 5）与真实 Caddy 链路冒烟（阶段 8）。

## 三、审查重点提示（供 Antigravity module-02）

1. Toast 弹窗真实浏览器验证（成功/报错均需实测）；
2. RFC-001 默认值兜底与前端必填校验的一致性；
3. RFC-002 全模块事务语义（notices/guides/tickets 是否统一"审计 flush → 末尾单次 commit"，只读无 commit）；
4. 新增 `list_for_ai` 系只读方法无 commit、limit 夹取；
5. 浏览器端到端：通知发布→师生可见→下架；FAQ/指南"就此事向 AI 提问"跳转；工单提交→指派→处理闭环；
6. `campus-data/README.md` 仅含公开数据。

## 四、验收门槛（module-02）

- [x] 开发完成 + 纯净 Commit（31f36b0）
- [x] 阶段 4 范围测试全绿（12 passed）+ 全量回归如实记录（54/1）
- [x] 前端 tsc/vite build 通过
- [ ] Antigravity 独立审查（initial-audit-report.md，含 Toast 与校园业务浏览器实测）
- [ ] 修复 + 复测（如需）
- [ ] 项目负责人验收

## 五、审查记录目录

```text
docs/quality-audit/module-02/
├── development-summary.md   ← 本文件
├── initial-audit-report.md  ← 待 Antigravity 产出
├── fix-record.md            ← 如需
├── retest-report.md         ← 待复测
└── screenshots/
```