# 阶段 5 AI 模型网关、RAG 与知识库开发计划（Diff-First · V1.1 修订稿）

- 版本：V1.1（2026-12-05，按技术战略顾问审查结论修订）
- 编制：主控 Agent｜提报对象：技术战略顾问复审（**先审后干；批准前不派发任何编码任务**）
- 依据：`06_阶段5开发计划_DiffFirst.md` V1.0 顾问审查意见（三项开工条件）；冻结契约 `agent-workspace/api-contract.md`（RFC-001/002/003）、`docs/architecture/*`、`documentation/API_SPECIFICATION.md` §4/§7.2/§7.4、ADR-006/007/010
- 路线保留：**先对照冻结契约、再按差异改动**（Diff-First）；不重写既有模块
- 修订日期记录：V1.0（草案）→ V1.1（本次：锁定基线/隔离知识库/网关防护/流式切换语义 四项修订）

---

## 〇、审查结论与修订响应（逐条落实）

| 条件 | 审查发现 | 本修订稿响应 |
|---|---|---|
| 1. 锁定基线、明确阶段 4 验收状态 | HEAD=`1de2a50`，功能基线=`f4c0297`；存档专项 21 通过、全量 63 通过/1 失败（知识库 PATCH）；证据索引仍为"待负责人验收"，复测通过≠正式验收 | 见 §一：写明验收记录分级、唯一失败项归属、阶段 5 起点锁定 |
| 2. 隔离知识库修复、补齐网关防护 | `knowledge/service.py` 两处 `refresh(document)` 未提交（L268/L341），由 5-B 单独验证；模型地址防护不能只做表单校验——管理端连通性探测/对话/Embedding 均发起出站请求 | 见 §三 D-05-01′ 与 §四 4.1：4 条出站路径统一防护、连接前执行；5-B 专项验证 refresh 修复后随阶段 5 提交 |
| 3. 流式主备切换改「待修正并验证」 | `gateway.py` 等待流式数据超时归为流中断（`_StreamInterruptedError`），未区分是否已输出正文；SSE 已开始后不能改 HTTP 状态码 | 见 §三 D-05-02′ 与 §四 4.2：状态机分别定义「首包超时可切备用」「正文已出→SSE error 帧」；验证 8s 首包/30s 整体；区分流前/流后失败语义 |

---

## 一、基线与阶段 4 验收状态（条件 1 落实）

### 1.1 仓库基线

| 项 | 值 |
|---|---|
| HEAD | `1de2a50`（复测报告/证据归档） |
| 阶段 4 最新功能验证基线 | **`f4c0297`**（独立修复 Commit：M02-P2-04 台账对齐 + M02-P1-01 列表分页回归） |
| 阶段 4 审查基线 | `be2f512`（Antigravity 第二轮复测对象，结论通过，tag v0.3.1） |
| 隔离中的未提交文件 | `backend/app/modules/knowledge/service.py`（阶段 5 专属，严禁混入其他提交） |

### 1.2 验收记录（分级，不混淆）

1. **独立复测：通过**（`docs/quality-audit/module-02/retest-report.md`，2026-12-05；10 项初审问题四层验证全部已修复）；
2. **存档测试凭据**（基于纯净 `f4c0297`，`git archive` 隔离实跑）：阶段 4 专项 **21 passed**；全量 **63 passed / 1 failed**，唯一失败 `test_knowledge_pipeline.py::test_expired_document_blocked_from_retrieval`（`knowledge/admin_router.py:226` PATCH 序列化 `updated_at` / MissingGreenlet）——该失败属知识库模块，即 §三 D-05-03′/5-B 的后置修复项，非 module-02 回归；
3. **正式验收：待项目负责人签认**（证据索引 EV-0040 状态维持"待负责人验收"）。**在负责人签认前，阶段 5 不派发编码任务**；本次仅为计划修订提报。

### 1.3 阶段 5 起点锁定

- 获批且阶段 4 正式验收后，阶段 5 各开发分支一律从 **`f4c0297`**（或验收时最新独立修复 Commit）拉起的纯净基线开始；
- 全量回归的"已知失败项白名单"= 仅 `test_expired_document_blocked_from_retrieval`（5-B 修复后必须移除该白名单，全量必须 0 失败）。

---

## 二、范围（不变）

| 任务 | 范围 |
|---|---|
| CM-AI-000 | 模型地址安全防护（SSRF，P0 安全项，4 条出站路径统一） |
| CM-AI-001 | AI 网关（主备容灾/连通测试）、每日配额与成本记账 |
| CM-AI-002 | 知识库管理、ARQ 异步解析切片、pgvector 检索、扫描件告警、生命周期（含 refresh 回归修复） |
| CM-AI-003 | Hybrid 意图路由、AgentSkill 底座、防注入受控 RAG、SSE 多轮对话、内置工具 |
| CM-AI-004 | 前端 AI 页面（ChatPage/useSSEChat/引用卡片/额度/后台知识库与模型配额页） |

---

## 三、Diff-First 差异清单（修订）

| # | 冻结要求 | 现有实现 | 修订后差异/动作 |
|---|---|---|---|
| D-05-01′ | 出站模型请求目标仅允许 `http(s)://` 且禁止回环/私网/链路本地/元数据地址；**在连接前执行**，覆盖全部出站路径 | `schemas` 无地址校验；`gateway.py` `_iter_stream_deltas`/`_request_chat`/`_request_embeddings` 与 `service.py test_config` 共 **4 处**直接使用 DB 中 `base_url` 发起 `httpx` 请求 | **新增统一防护** `assert_safe_base_url(url)`（协议白名单 + 主机解析租户内网段/回环/链路本地/`169.254.169.254`/`localhost`/容器主机名的拒绝清单）；**双防线**：schema validator（入库前）+ 4 处连接前运行时调用（防历史脏数据/绕过）；单测覆盖 |
| D-05-02′ | **流式主备切换**：首包（连接建立→收到首块/首响应头）超时 8s、429/5xx/连接错误**且尚未输出任何正文**时写 FAILED 流水并切 BACKUP 重试一次；**正文已输出后**任何中断不切备用，以 SSE `error` 帧结束；整体上限 30s | `_chat_stream` 对 `asyncio.wait_for` 超时**一律** `raise _StreamInterruptedError`（未区分 `yielded_any`），首块等待超时（尚未吐正文）也不切备用；无累积式整体 30s 上限（仅每块 `config.timeout_seconds or 30`） | **状态机修正**：TimeoutError 按 `yielded_any` 分流（False→按首包超时处理：FAILED 流水 + `continue` 下一 attempt；True→流中断抛错不重试）；增加**任务级总 deadline**（默认 30s，经 `asyncio.timeout`/累加计时），超限即中止；SSE 语义分层见 §四 4.2 |
| D-05-03′ | 知识库：上传/更新结束后返回对象 `updated_at` 等 server_default/onupdate 列可用；过期文档立即退出检索 | 工作区未提交改动在 `create/upload`（L268）与 `update`（L341）两处 `commit()` 后 `await self.session.refresh(document)`；全量回归中 `test_expired_document_blocked_from_retrieval` 仍失败（`admin_router.py:226` 序列化 `updated_at`） | **由 5-B 单独验证并随阶段 5 提交**：① `PATCH /admin/knowledge/documents/{id}` 返回 200 且 `updated_at` 正常序列化；② `effective_status=EXPIRED` 后检索立即零命中；③ 全量移除已知失败白名单后 0 失败 |
| D-05-04 | RAG：上传→解析→扫描件判定→切片（600/100）→Embedding（1024 维批≤10）→强过滤检索→阈值 0.45→引用 | 已实现（其余用例全绿） | 复核 + 真实 Embedding 端到端（无凭据时标"未验证"） |
| D-05-05 | SSE 五帧 + meta 可选字段 + 无依据拒答 + 沙箱 + 内置工具 | 已实现 | 复核；工具调用与执行日志对接阶段 6 |
| D-05-06 | 配额：分钟限流 + Asia/Shanghai 日配额 + ADMIN 豁免 + 策略缓存 | 已实现 | 复核 |
| D-05-07 | 管理员模型 Key 掩码/AES 存储/测试连接 | 已实现 | 复核；test_config 接入 D-05-01′ 连接前防护 |
| D-05-08 | 前端 AI 页：流式打字机/引用卡片/中断/超额提示 | 已实现 | 契约复核 + Toast 回归联动验证 |

---

## 四、关键设计修订（本次新增，供复审重点核对）

### 4.1 出站请求统一防护（CM-AI-000）

- 实现位置：`backend/app/core/net_guard.py`（或 `ai_gateway/security.py`）提供 `assert_safe_base_url(base_url: str) -> None`，违规抛 `BadRequestError`（管理端配置路径）/`AiProviderUnavailableError`（运行时路径，含脱敏原因）；
- **拦截清单**：非 `http/https` 协议；host 为 `localhost`/`*.localhost`；IP 解析落在回环（127/8、::1）、私网（10/8、172.16/12、192.168/16、fc00::/7）、链路本地（169.254/16、fe80::/10）、云元数据（169.254.169.254）、容器/编排主机名（`host.docker.internal`、`*.internal`）；
- **调用点（连接前，全部 4 处）**：`gateway._iter_stream_deltas`、`gateway._request_chat`、`gateway._request_embeddings`、`service.test_config`；
- **双防线**：`AiModelCreate/AiModelUpdate.base_url` 增加 validator（入库前拒绝）；运行时 4 处再校验（防历史数据/绕过 DB 写入）；
- 单测：`test_ai_gateway_and_quotas.py` 新增 6 类非法地址拒绝 + 合法公网地址放行。

### 4.2 流式主备切换状态机（修正 D-05-02′）

**分层错误语义（SSE 关键）**：
1. **流开始前失败**（尚未向浏览器发送 SSE 头）：返回标准 HTTP 错误包络——主备均失败 → `503 AI_PROVIDER_UNAVAILABLE`；限流/配额 → 429；
2. **流开始后失败**（SSE 200 头已发送，状态码不可再变更）：仅以 `error` 帧结束（携带 `code`/脱敏 message），不写 `done`；
3. **切换时机**：仅当 `yielded_any == False` 时允许切 BACKUP（首包 8s 超时、429/5xx、连接错误）；一旦 `yielded_any == True`，任何后续中断均不切换（避免正文拼接错乱），直接 error 帧；
4. **超时**：首包 8s（连接→首块/响应头）；单块等待 ≤ `config.timeout_seconds`；**任务级总 deadline 30s**（`asyncio.timeout` 包裹整体编排），超限中止并 error 帧；
5. **验证**：pytest（mock 上游：首包超时→is_fallback=true 双流水；正文已吐后断流→error 帧且不重试）+ 真实上游联调（有 Key 时，否则标未验证）；chat/service 与 gateway 边界按此对齐。

### 4.3 知识库 refresh 回归（5-B 专项）

- 两处 `await self.session.refresh(document)`（L268 上传后、L341 更新后）保留并验证；
- 验收：PATCH 文档 200 + `updated_at` 可序列化；EXPIRED 立即退出检索；删除级联不变；
- 该改动随阶段 5 的 5-B 提交（Commit 不混入其他阶段）。

---

## 五、并行执行计划与顺序

| 阶段 | 分支 | 内容 | 写集 | 备注 |
|---|---|---|---|---|
| 只读复核（可并行，扫码级） | 5-A/5-B/5-C/5-D | 对照冻结契约只读核对，产出差异细目 | 只读 | **获批前允许只读复核，不写码** |
| 获批后第一批（并行锁行为） | **5-A** | CM-AI-000 防护 + D-05-02′ 流式状态机修正 + 单测 | `ai_gateway/**`、`core/net_guard.py`（新）、`tests/test_ai_gateway_and_quotas.py` | 先锁定网关行为 |
| | **5-B** | 知识库 refresh 回归验证与随批提交 | `knowledge/service.py`（既有改动）、`tests/test_knowledge_pipeline.py` | 独立验证 D-05-03′ |
| 第二批（联验） | 5-C／5-D | 对话路由与前端 AI 页契约复核 + 联验「上传入库→检索→流式回答→引用溯源」 | `chat/**`／`frontend/**` | 5-A/5-B 完成后启动 |
| 收口 | 主控+测试 | 纯净 Commit 全量回归（0 失败白名单）＋真实模型/Embedding 端到端（无凭据标未验证）＋module-03 独立审查 | — | 见 §六 |

---

## 六、验收标准（阶段 5 收口）

1. **纯净提交全量回归通过**：`pytest tests/` 在 `git archive` 纯净快照上 **0 failed**（D-05-03′ 修复后白名单清空）；
2. **真实端到端**：至少 1 个真实模型 Key 完成「提问→流式→引用」；真实 Embedding 完成文档入库与检索（**无凭据则明确标"未验证"，不得用 mock 冒充**）；
3. **安全**：SSRF 6 类非法地址单测全绿；流式错误语义（首包切换/正文后 error 帧）用例全绿；
4. 前端 `tsc --noEmit` + `vite build` 退出码 0；
5. **module-03 独立审查通过**（Antigravity），P0/P1 清零。

---

## 七、风险与依赖

| 风险 | 缓解 |
|---|---|
| 真实模型/Embedding Key 不可用 | 提前向项目负责人申请测试 Key；无凭据如实标未验证 |
| D-05-02′ 改动触及核心链路 | 先补状态机单测（mock 上游）锁定行为，再真实联调 |
| 知识库未提交改动被误提交混入 | 5-B 专项 Commit 独立边界；主控 `git show --stat` 核验 |
| 12-17 演示冻结倒计时 | 获批后按 §五顺序执行；阶段 6（五类 Agent）为关键路径，建议并行预研 |

---

## 八、复审请求

请技术战略顾问复核本 V1.1 修订稿（重点：§一 基线/验收分级、§三 D-05-01′/D-05-02′/D-05-03′、§四 4.1 四路径防护与 4.2 状态机、§五 执行顺序、§六 收口标准）。**批准后**，主控才发布编码任务并派发专业 Agent；在此之前仅执行只读复核。