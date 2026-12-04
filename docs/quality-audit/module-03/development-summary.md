# module-03 模块开发总结（阶段 5：AI 网关 / RAG / 知识库 / 对话）

- 审查批次：module-03（CM-AI-000/001/002/003/004，阶段 5）
- 提交时间：2026-12-05
- 开发平台：华为云码道 CodeArts（主控 + 后端 AI C2 + 知识库 K1 + 前端 D6 + 测试部署 E3）
- 基线：阶段 5 唯一开工基线 `f4c0297`（阶段 4 正式验收）
- 提交版本（四条链路的专属 Commit）：
  - 5-B 知识库回归：`4846177`
  - 5-A 网关锁定：`21e6562`
  - 5-C 对话 SSE 边界：`f9f8922`
  - 5-D 前端 AI 页：`e08d939`（HEAD）
- 审查状态：⏳ 待 Antigravity 独立审查（module-03）

## 一、按顾问三条派单口径的落实结果

| 口径 | 落实 |
|---|---|
| **5-A：8s 按首个有效正文计 / 30s 共享上限 / 四路径实际目标防护** | ✅ `net_guard.py`：协议白名单 + 回环/私网/链路本地/元数据/容器主机名拦截；`validate_base_url_literal`（入库）+ `async_assert_safe_base_url`（连接前 DNS 全解析断言，fail-closed，防 DNS 重绑定）；四路径（`_iter_stream_deltas`/`_request_chat`/`_request_embeddings`/`test_config`）全部连接前调用；`follow_redirects=False`；首包仅以**首个非空 delta** 判定；`TOTAL_BUDGET_SECONDS=30` 主备共享、切换不重置（`deadline=monotonic()+30s`，wait 取 `min(8s, remaining)`）；状态机 `yielded_any` 分流（False→FAILED 切 BACKUP 重试一次；True→STREAM_BROKEN 不切换） |
| **5-C：SSE 响应边界** | ✅ `chat/service.stream_chat_message` 分层：路由先 `get_owned_conversation`+`precheck_message`（流前失败→HTTP 包络 429）；`StreamingResponse` 后任何异常（含零正文）→ SSE `error` 帧、**不发 done**；`AppError.code` 直接沿用（`AI_PROVIDER_UNAVAILABLE`）；未知异常脱敏 `INTERNAL_ERROR` |
| **5-B：知识库隔离修复** | ✅ 两处 `refresh(document)`（L268 防御性 / L341 PATCH 500 修复）；根因在 service 层（commit 后 `updated_at` onupdate 未回读→序列化 MissingGreenlet），冻结文件 `admin_router.py:226` 无需改动（实证） |
| **收口** | 纯净全量回归见 §三（E3 报告）；**真实模型/Embedding 端到端 = 未验证（无凭据）**，不得据此签收 |

## 二、变更文件与提交明细

| Commit | 文件 | 内容 |
|---|---|---|
| `4846177` | `knowledge/service.py`（+2）、`tests/test_knowledge_pipeline.py`（+24） | refresh×2 + PATCH 序列化用例 |
| `21e6562` | `core/net_guard.py`（新 165 行）、`ai_gateway/{gateway,service,schemas}.py`、`tests/test_ai_gateway_and_quotas.py` | SSRF 四路径 + 状态机 + 13 新用例 |
| `f9f8922` | `chat/service.py`、`tests/test_chat_and_rag.py`（+103） | SSE 边界三层异常 + 3 新用例 |
| `e08d939` | `frontend/src/hooks/useSSEChat.ts`（+4） | 终态帧优先、error 不误显成功 |

## 三、实跑结果（各链路）

| 验证 | 结果 |
|---|---|
| 5-B 专项（容器） | **6 passed，EXIT=0**；对照基线复现 PATCH 500（ResponseValidationError/MissingGreenlet @ admin_router.py:226）→ 修复后通过 |
| 5-A 专项（容器） | **22 passed，EXIT=0**（11 既有 + 13 新增：非法地址/四路径拦截/首正文超时切备用/正文后断流不重试/30s 不重置） |
| 5-C 专项（容器） | **9 passed，EXIT=0**（新增 3：流前包络 429 / 流后 error 帧无 done / 零正文流后 error 帧） |
| 5-D 前端 | `tsc --noEmit` **0**；`npm run build` **0**（2018 modules） |
| 工作树全量（合并） | **81 passed / 0 failed，EXIT=0**（48.36s）——原阶段 5 白名单唯一失败已转绿 |
| **纯净 `e08d939` 全量** | 见 `evidence/08-testing-reports/阶段5_module03纯净回归报告.md`（E3 出具） |

## 四、未验证项（如实标注，不计签收）

1. **真实模型 + 真实 Embedding 端到端**（上传入库→检索→流式回答→引用溯源）：**未验证**（无 API Key 凭据）；
2. 真实网关主备全失败下的实机 UI「流后 error 帧」呈现：**未验证**（仅契约复核 + 类型/构建 + 模拟用例）；
3. reindex 端点同类 `updated_at` 过期风险（K1 观察项）：**未纳入本轮修复**，建议主控确认是否另立（不在 5-B 验收范围）。

## 五、审查重点提示（供 Antigravity module-03）

1. `net_guard` 拦截清单完备性与 `async` DNS 断言时序（连接前）；
2. 首包“首个非空 delta”判定与 30s 共享 deadline 是否严格等价于顾问口径；锚定 mock 用例即可复核；
3. SSE 头前/头后失败分层的真实 HTTP 语义（429/503 vs error 帧）；
4. knowledge refresh 修复是否覆盖 upload/update 两路径且无副作用；
5. 前端 error 帧不误显成功的实机行为（无 Key 场景下用离线/mock）。

## 六、收口门禁（阶段 5 签收条件）

- [x] 四条链路开发完成 + 各专属 Commit（边界纯净）
- [ ] **纯净全量回归 0 失败**（E3 报告）
- [ ] **真实模型与 Embedding 端到端验证**（无凭据 → 待补；当前记「未验证」不得签收）
- [ ] module-03 独立审查通过（P0/P1 清零）

## 七、记录目录

```text
docs/quality-audit/module-03/
├── development-summary.md   ← 本文件
├── initial-audit-report.md  ← 待 Antigravity 产出
├── fix-record.md / retest-report.md / screenshots/
```