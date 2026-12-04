# 阶段 4 · M02-P1-01 管理列表分页回归 · pre-verify 报告

- 任务：R4-04 补齐 M02-P1-01 分页回归（通知/FAQ/指南管理列表 page_size 边界）
- 阶段：阶段 4——校园业务模块
- 标签：**pre-verify（working tree）**（非纯净 Commit；正式 pure-commit 复跑待主控提交独立修复 Commit 后进行）
- 报告日期：2026-12-05
- 执行环境：Windows 11 宿主 + Docker Desktop（Linux 容器）
  - 镜像：`campusmind-api:latest`（pytest 9.2.0、anyio 4.16.0、Python 3.12.16）
  - 依赖服务：`campusmind-postgres`（healthy）、`campusmind-redis`（healthy），`--network campusmind_default`
  - 代码挂载：`D:\CampusMind\backend:/app`（**当前工作区**，含未提交改动）

> 严重声明：本报告只记录真实执行的命令与真实输出/退出码。本次为工作区 pre-verify，**工作区包含他线未提交的 `knowledge/service.py` 修复（+2 行脏改动）**，故全量中知识库用例转绿，属工作区事实，已在 §3 如实说明。

---

## 1. 新增测试（写集：backend/tests/test_notices_and_guides.py）

新增 3 个分页边界用例（复用 `admin_headers`（ADMIN）夹具，校验包络 `data.items/page_size` 与越界错误）：

| 用例 | 端点 | 断言 |
|---|---|---|
| `test_admin_notices_list_page_size_boundary` | `GET /api/v1/admin/notices` | page_size=100 → 200 且 `data.page_size==100`、`items` 为列表；page_size=101 → 400 且 `code==VALIDATION_ERROR` |
| `test_admin_faqs_list_page_size_boundary` | `GET /api/v1/admin/faqs` | 同上 |
| `test_admin_guides_list_page_size_boundary` | `GET /api/v1/admin/guides` | 同上 |

- 公共断言辅助：`_assert_admin_pagination_boundary(client, admin_h, path)`。
- 契约依据：三端点 Query 参数 `page_size: int = Query(default=20, ge=1, le=100)`（越界 → `RequestValidationError` → 全局处理器返回 400 / `VALIDATION_ERROR`，见 `app/main.py`）。

---

## 2. 阶段 4 专项测试（命令与真实输出）

- 命令（PowerShell 直调 docker.exe，无 git-bash 管道）：
  ```
  docker run --rm --network campusmind_default -v D:\CampusMind\backend:/app \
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
  ========== 21 passed, 1 warning in 16.24s ==========
  ```
- **结果：21 passed，退出码 0**（test_notices_and_guides 12 + test_service_requests 9；新增 3 分页用例全绿）。

---

## 3. 全量回归（命令与真实输出）

- 命令（PowerShell 直调 docker.exe）：
  ```
  docker run --rm --network campusmind_default -v D:\CampusMind\backend:/app \
    -e TEST_DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@campusmind-postgres:5432/campusmind_test \
    -e TEST_REDIS_URL=redis://campusmind-redis:6379/15 \
    campusmind-api:latest python -m pytest tests/ -v --tb=short -p no:cacheprovider
  ```
- 真实输出摘要：
  ```
  collected 64 items
  ========== 64 passed, 1 warning in 39.26s ==========
  ```
- **结果：64 passed / 0 failed，退出码 0。**

### 3.1 关键说明（工作区事实）

- 64 项 = 上一阶段 full（61 项）+ 本次新增 3 个分页用例。
- **知识库用例 `test_knowledge_pipeline.py::test_expired_document_blocked_from_retrieval` 本次 PASSED**：因**当前工作区存在未提交的 `backend/app/modules/knowledge/service.py` 修复（`git diff` 显示 +2 行，属阶段 5 他线改动）**，pre-verify 挂载工作区代码故该用例转绿。
- 结论：本 pre-verify 全量绿不代表阶段 5 已并入阶段 4；正式 pure-commit 复跑（纯净提交不含 knowledge/service.py 改动）时，该用例预计仍会 FAILED（阶段 5 保留项），届时将如实汇报。

---

## 4. 工作区状态（如实记录）

`git status --short` 显示：

- `M backend/app/modules/knowledge/service.py`（+2 行，**非本任务改动**，阶段 5 他线）
- `M backend/tests/test_notices_and_guides.py`（**本任务新增 3 分页用例**）
- `M campus-data/README.md`、`M docs/quality-audit/module-02/fix-record.md`、以及其他未跟踪文档/截图（非本任务改动）
- 本报告文件为新增未跟踪文档

本任务**仅**修改 `backend/tests/test_notices_and_guides.py` 并新增本报告；未触碰 `backend/app/**`、`frontend/**`、`knowledge/service.py`。

---

## 5. 命令退出码汇总

| # | 范围 | 标签 | 命令（要点） | 退出码 | 结果 |
|---|---|---|---|---|---|
| 1 | 阶段4专项 | pre-verify (working tree) | `pytest tests/test_notices_and_guides.py tests/test_service_requests.py` | 0 | 21 passed |
| 2 | 全量回归 | pre-verify (working tree) | `pytest tests/` | 0 | 64 passed / 0 failed（含工作区未提交 knowledge 修复） |

---

## 6. 未验证 / 说明

1. 本报告为 **pre-verify（工作区）**；尚未在纯净 Commit 上复跑，待主控提交独立修复 Commit 后执行 pure-commit 复核。
2. 全量知识库用例转绿依赖工作区未提交的 `knowledge/service.py` 修复；纯净复跑时预计恢复为阶段 5 保留失败（届时如实汇报）。
3. 未做真实部署链路冒烟（仅单测层）。

---

## 7. 结论

1. 已补齐 M02-P1-01 分页回归：管理端 **通知/FAQ/指南** 三列表 `page_size=100→200`、`101→400 VALIDATION_ERROR` 断言全部通过。
2. pre-verify（工作区）：阶段 4 专项 **21 passed（exit 0）**；全量 **64 passed / 0 failed（exit 0）**。
3. 正式 pure-commit 复跑待主控提交纯净修复 Commit 后进行。