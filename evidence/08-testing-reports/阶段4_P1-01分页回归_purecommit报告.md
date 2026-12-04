# 阶段 4 · M02-P1-01 管理列表分页回归 · pure-commit 复跑报告

- 任务：R4-04 正式复跑（M02-P1-01 分页回归，独立修复 Commit）
- 阶段：阶段 4——校园业务模块
- 标签：**pure-commit**
- 纯净 Commit：**f4c0297**（`fix: M02-P2-04分类台账对齐修正与M02-P1-01列表分页回归（基线be2f512）（v0.3.2）`）
- 复跑日期：2026-12-05
- 执行环境：Windows 11 宿主 + Docker Desktop（Linux 容器）
  - 镜像：`campusmind-api:latest`（pytest 9.2.0、anyio 4.16.0、Python 3.12.16）
  - 依赖服务：`campusmind-postgres`（healthy）、`campusmind-redis`（healthy），`--network campusmind_default`
  - 代码：`git archive f4c0297` 导出至 `D:\tmp\r404_pure`，容器挂载 `/app` 隔离实跑（**纯净快照**）

> 严重声明：本报告只记录真实执行的命令与真实输出/退出码，未做任何伪造。

---

## 1. 纯净 Commit 与隔离校验

| 校验项 | 方式 | 结果 |
|---|---|---|
| 纯净提交 | `git show --stat f4c0297` | ✅ `fix: M02-P2-04…与M02-P1-01列表分页回归（基线be2f512）（v0.3.2）` |
| 变更文件数 | `git show --name-only f4c0297` | ✅ **恰 4 文件**：`backend/tests/test_notices_and_guides.py`、`campus-data/README.md`、`docs/quality-audit/module-02/fix-record.md`、`evidence/08-testing-reports/阶段4_P1-01分页回归_preverify报告.md` |
| 零混入 knowledge/service.py | `git diff f4c0297^ f4c0297 -- backend/app/modules/knowledge/service.py` | ✅ **diff 为空**；其 blob `75fbcb88…`（基线版本，不含未提交知识库修复） |
| 隔离执行 | `git archive f4c0297 \| tar -x -C /d/tmp/r404_pure` | ✅ 纯净快照导出 |
| 3 新分页用例在纯净快照 | grep 导出文件 | ✅ `test_admin_{notices,faqs,guides}_list_page_size_boundary` 均在 |

---

## 2. 阶段 4 专项测试（真实输出）

- 命令（容器内，纯净快照）：
  ```
  docker run --rm --network campusmind_default -v D:\tmp\r404_pure\backend:/app \
    -e TEST_DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@campusmind-postgres:5432/campusmind_test \
    -e TEST_REDIS_URL=redis://campusmind-redis:6379/15 \
    campusmind-api:latest \
    python -m pytest tests/test_notices_and_guides.py tests/test_service_requests.py -v --tb=short
  ```
- 真实输出摘要：
  ```
  collected 21 items
  test_notices_and_guides.py … test_admin_notices_list_page_size_boundary PASSED
                              … test_admin_faqs_list_page_size_boundary PASSED
                              … test_admin_guides_list_page_size_boundary PASSED
  test_service_requests.py  … (9 passed)
  ========== 21 passed, 1 warning in 15.87s ==========
  ```
- **结果：21 passed，退出码 0（与预期 21 passed 一致）。**

---

## 3. 全量回归（真实输出）

- 命令（容器内，纯净快照）：`python -m pytest tests/ -v --tb=line -p no:cacheprovider`
- 真实输出摘要：
  ```
  collected 64 items
  ==================== short test summary info ====================
  FAILED tests/test_knowledge_pipeline.py::test_expired_document_blocked_from_retrieval
  ========== 1 failed, 63 passed, 1 warning in 40.10s ==========
  ```

### 3.1 分别汇报

| 范围 | 结果 | 退出码 |
|---|---|---|
| **阶段 4 范围**（`test_notices_and_guides.py` + `test_service_requests.py`） | **21 passed / 0 failed** | 0 |
| **全量**（`tests/`，64 项） | **63 passed / 1 failed** | 1 |

### 3.2 唯一失败项（预期差异，非回归）

- 失败用例：`tests/test_knowledge_pipeline.py::test_expired_document_blocked_from_retrieval`
- 位置：`PATCH /api/v1/admin/knowledge/documents/{document_id}` → `app/modules/knowledge/admin_router.py:226`
- 根因（真实 traceback 摘要）：`ResponseValidationError` → `MissingGreenlet: greenlet_spawn has not been called; can't call await_() here`（knowledge 文档更新后 `updated_at` 惰性加载）。
- 判定：该缺陷位于 **knowledge 模块（阶段 5）**，纯净快照 f4c0297 **不含未提交的 `knowledge/service.py` 修复**（diff 已核实为空），故按预期仍 FAILED —— 这是**已验证的预期差异，而非本次修复回归**。

---

## 4. 与 pre-verify（工作区）对比

| 项目 | pre-verify（工作区，含未提交 knowledge 修复） | pure-commit（f4c0297，纯净快照） | 差异说明 |
|---|---|---|---|
| 阶段4专项（notices+service） | 21 passed / 0 failed | 21 passed / 0 failed | ✅ 完全一致 |
| 全量 `tests/`（64 项） | 64 passed / 0 failed | 63 passed / 1 failed | 差 1 项 = knowledge 用例 |
| 失败项 | 无 | 仅 `test_expired_document_blocked_from_retrieval` | 工作区因含未提交 knowledge 修复而转绿；纯净快照无该修复故仍红——**已核实的预期差异** |

> 结论：除 knowledge 阶段 5 这一已核实预期项外，pure-commit 与 pre-verify 结果完全一致；阶段 4 范围与新增 3 分页用例在纯净提交上均 21/21 全绿，无回归。

---

## 5. 命令退出码汇总

| # | 范围 | 标签 | 命令（要点） | 退出码 | 结果 |
|---|---|---|---|---|---|
| 1 | 阶段4专项 | pure-commit f4c0297 | `pytest tests/test_notices_and_guides.py tests/test_service_requests.py` | 0 | 21 passed |
| 2 | 全量回归 | pure-commit f4c0297 | `pytest tests/` | 1 | 63 passed / 1 failed（knowledge 阶段5保留） |

---

## 6. 未验证 / 说明

1. knowledge 失败属阶段 5，纯净快照不含其修复，按计划保留，非本次回归。
2. 仅覆盖单测层，未做真实部署链路冒烟。
3. 本报告为复跑产物，生成于 f4c0297 提交之后（不属该提交内容）。

---

## 7. 结论

1. 基于纯净 Commit **f4c0297**：阶段 4 专项 **21 passed（exit 0）**，含新增 3 个管理列表分页边界用例（notices/faqs/guides：page_size=100→200、101→400 VALIDATION_ERROR）全绿。
2. 全量 **63 passed / 1 failed（exit 1）**，唯一失败为 knowledge 阶段 5 预期保留项；64 项 = 上轮 61 + 新增 3，无回归。
3. 与 pre-verify 唯一差异为 knowledge 用例（预期），其余完全一致，满足纯净实跑红线。