# 阶段 5 · module-03 纯净回归报告（S5-E 收口）

- 任务：S5-E 阶段 5 收口验证（纯净 Commit 全量回归 + 前端 tsc/build + 未验证清单）
- 阶段：阶段 5——AI 核心模块（module-03）
- 标签：**pure-commit**
- 纯净 Commit：**e08d939609d7ac5cb75b5208b83f62be8ec2cfe7**（HEAD）
  - 阶段 5 提交链：`e08d939`(S5-D) → `f9f8922`(S5-C) → `21e6562`(S5-A) → `4846177`(S5-B) → 基线 `f4c0297`
- 报告日期：2026-12-05
- 执行环境：Windows 11 宿主 + Docker Desktop（Linux 容器）
  - 镜像：`campusmind-api:latest`（pytest 9.2.0、anyio 4.16.0、Python 3.12.16）
  - 依赖服务：`--network campusmind_default`；`TEST_DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@postgres:5432/campusmind_test`、`TEST_REDIS_URL=redis://redis:6379/15`（容器 healthy）
  - 代码：`git archive e08d939` 导出至 `D:\tmp\s5_pure`，容器挂载 `/app` 隔离实跑（纯净快照）
  - 前端构建：宿主 Node v26.13.1 + 工作区 `frontend/node_modules`（Windows 原生依赖，源码为纯净导出）

> 严重声明：本报告只记录真实执行的命令与真实输出/退出码，未做任何伪造。**真实 LLM/Embedding 端到端联调因无 API Key 未执行，按未验证处理、不计入收口签认**（详见 §5）。

---

## 1. 提交范围与血统校验

`git log --oneline` 确认阶段 5 四个提交依次位于 HEAD 之前且血统连续：

```
e08d939 fix: S5-D 前端AI页终态帧优先与error不误显成功（契约复核tsc/build 0）
f9f8922 fix: S5-C 对话SSE响应边界（流前HTTP包络/流后error帧不发done）+AppError对接用例
21e6562 fix: S5-A 网关锁定（SSRF四路径连接前防护+流式状态机8s首正文/30s共享上限）（基线f4c0297）
4846177 fix: S5-B 知识库PATCH updated_at序列化refresh回归修复与用例（基线f4c0297）
```

各提交变更文件均在阶段 5 范围内：

| 提交 | 变更文件 | 范围判定 |
|---|---|---|
| 4846177 (S5-B) | `backend/app/modules/knowledge/service.py`、`backend/tests/test_knowledge_pipeline.py` | ✅ knowledge |
| 21e6562 (S5-A) | `backend/app/core/net_guard.py`、`backend/app/modules/ai_gateway/{gateway,schemas,service}.py`、`backend/tests/test_ai_gateway_and_quotas.py` | ✅ net_guard/ai_gateway |
| f9f8922 (S5-C) | `backend/app/modules/chat/service.py`、`backend/tests/test_chat_and_rag.py` | ✅ chat |
| e08d939 (S5-D) | `frontend/src/hooks/useSSEChat.ts` | ✅ frontend useSSEChat |

> 结论：四提交文件集全部落在允许范围（ai_gateway / net_guard / chat / knowledge / tests / frontend useSSEChat），无越界。（`f4c0297..e08d939` 合并 diff 另含中间 docs/task-board 文档提交，属计划/证据文档，非代码越界。）

---

## 2. 全量回归（pure-commit，真实输出）

- 命令（PowerShell 直调 docker.exe，无 git-bash 管道）：
  ```
  docker run --rm --network campusmind_default -v D:\tmp\s5_pure\backend:/app \
    -e TEST_DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@postgres:5432/campusmind_test \
    -e TEST_REDIS_URL=redis://redis:6379/15 \
    campusmind-api:latest python -m pytest tests/ -q
  ```
- 真实输出：
  ```
  ........................................................................ [ 88%]
  .........                                                                [100%]
  =========================== warnings summary ===========================
  ../usr/local/lib/python3.12/site-packages/fitz/__init__.py:17
    FutureWarning: The `fitz` API is deprecated and will be removed in future. Use `import pymupdf` instead.
  ================ 81 passed, 1 warning in 46.68s ================
  ```
- **结果：81 passed, 0 failed，退出码 0。**（`-q` 全绿，无 `F`/`E`）
- 关键回归点：`test_knowledge_pipeline.py::test_expired_document_blocked_from_retrieval`（此前阶段 5 前已知失败项）现已 **PASSED**——纯净快照 `knowledge/service.py` blob 已更新为 `8020949a…`（S5-B 修复已入库），符合预期。

---

## 3. 前端类型检查与生产构建（pure-commit，真实输出）

- 方式：纯净前端 `git archive e08d939` 导出至 `D:\tmp\s5_fe`，复用工作区 `frontend/node_modules`（Windows 原生依赖，无法在 Linux 容器运行），宿主 Node v26.13.1 执行；源码为纯净版（含 S5-D 的 `useSSEChat.ts`）。
- `npx --no-install tsc --noEmit`：
  ```
  TSC_EXIT=0
  ```
- `npm run build`（`tsc && vite build`）：
  ```
  vite v5.4.21 building for production...
  ✓ 2018 modules transformed.
  ✓ built in 5.23s
  dist/assets/index-BwKe3E-g.js  374.88 kB │ gzip: 119.70 kB
  BUILD_EXIT=0
  ```
- **结果：tsc 退出码 0；vite build 退出码 0。**（`ChatPage` 分块 20.11 kB，较修复前变化，印证 S5-D 前端改动生效。）

---

## 4. 命令退出码汇总

| # | 检查项 | 标签 | 命令（要点） | 退出码 | 结果 |
|---|---|---|---|---|---|
| 1 | 全量后端回归 | pure-commit e08d939 | `python -m pytest tests/ -q` | 0 | 81 passed / 0 failed |
| 2 | 前端类型检查 | pure-commit e08d939 | `npx --no-install tsc --noEmit` | 0 | 通过 |
| 3 | 前端生产构建 | pure-commit e08d939 | `npm run build` | 0 | 通过 |

---

## 5. 未验证清单（如实标注，不计入收口签认）

以下项**未执行/无法验证**，不得计入通过项，须在具备真实凭据与网络的环境中补测：

1. **真实 LLM 端到端**：当前环境**无真实大模型 API Key/网络**，全部 LLM 调用由 conftest 的 mock（`mock_llm`/`llm_http_mock`）替代；**未对真实大模型供应商做真实请求验证**。
2. **真实 Embedding 端到端**：同上，Embedding 由 mock 向量替代，**未验证真实嵌入服务连通与语义质量**。
3. **真实上游故障切换/限流**：AI 网关主备切流、503 failover、分钟限流等仅以 mock 模拟，未对真实上游做故障注入验证。
4. **SSRF net_guard 真实网络防护**：四路径连接前防护以单测验证判定逻辑，**未对真实私有网段/元数据端点做真实网络请求验证**。
5. **SSE 真实流式网关链路**：对话 SSE 的流前/流后边界以 mock 上游验证帧序，**未在真实网关+真实上游下做端到端流式验证**。
6. **真实部署链路**：未拉起 `caddy + api` 生产编排做端到端 HTTP/HTTPS 冒烟。
7. **前端构建在宿主执行**：受 Windows `node_modules` 与 Linux 容器不兼容限制，tsc/build 在宿主而非容器内执行（源码为纯净 Commit）。

---

## 6. 结论

1. 基于纯净 Commit **e08d939**（含 S5-A/B/C/D 四提交，文件范围全部合规）：**全量 81 passed / 0 failed，退出码 0**；此前知识库 PATCH 已知失败项已转绿。
2. 纯净前端 **`tsc --noEmit` 与 `vite build` 均退出码 0**。
3. **真实 LLM/Embedding 端到端等 7 项未验证**（无 API Key/网络），已如实标注，不计入收口签认；须在具备真实凭据环境补测后方可对 AI 能力做最终签认。