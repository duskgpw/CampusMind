# CampusMind AI 与 Agent 实现情况盘点（第一阶段 · 现状基线）

- 盘点时间：2026-12-10；基线 `8360b6b`；只读
- 结论前置：**AI 主链路为真实实现**（真实大模型、真实向量检索、真实工具调用、真实多 Agent 汇总），无"伪 AI"；唯一"模拟"在于业务数据源（学生/教师演示数据集）。

## 一、大模型是否真实调用 —— 已真实实现

| 证据 | 说明 |
| --- | --- |
| `ai_gateway/gateway.py` | 统一 OpenAI 兼容调用；主备切换；`_MAX_ATTEMPTS=2`；embedding 独立 20s 连接超时 |
| 实库配置 | CHAT `deepseek-chat` @ api.deepseek.com；EMBEDDING `text-embedding-v3` @ dashscope（真实端点） |
| 运行证据 | 32 题评测真实回答带【资料N】；Q32 容灾实测 `CHAT FAILED(UNSAFE_OUTBOUND_URL)` + `CHAT SUCCESS(is_fallback=true)` 双流水 |
| 计费/审计 | `ai_usage_logs`（usage_type/tokens/is_fallback）；`quotas/service._used_today` 只统计 `CHAT`；多 Agent 子调用 `CHAT_SUBAGENT` 不扣次 |

## 二、知识库解析/切片/向量化/检索 —— 已真实实现

| 环节 | 实现 | 证据 |
| --- | --- | --- |
| 解析 | PyMuPDF（PDF）+ python-docx（Word），扫描件拦截 | `knowledge/parsers.py`；扫描件负例 FAILED（状态机 `processing_status`） |
| 切片 | 分块器 + token 统计 | `knowledge/chunker.py`；实测 36 文档 → 709+ 切片 |
| 向量化 | 百炼 text-embedding-v3 1024 维，ARQ 异步 | `knowledge/tasks.py` + `worker.py` |
| 入库状态 | PENDING→PROCESSING→READY/FAILED | 实测 36 READY / 0 FAILED |
| 检索 | pgvector + 分类优先 + 质量门 0.58 + 全库回退 | `knowledge/retriever.py`；`orchestrator._retrieve` |

## 三、RAG 是否真正参与回答 —— 已真实实现

- 检索结果按 `<untrusted_campus_docs><doc index="N">` 注入系统提示（`prompts.wrap_untrusted_docs`）。
- 回答强制【资料N】标注，引用卡片与编号 1:1（按文档聚合 `group_chunks_by_document`）。
- 无依据时走 `NO_EVIDENCE_INSTRUCTION` 拒答；部分依据走 `PARTIAL_EVIDENCE_INSTRUCTION` 先答已确认。
- 证据：Q21（无答案）已确认 4 项 + 待核实 3 项；Q28/Q29/Q30 引用统一 1..N（单 H1）。

## 四、来源引用与可信度处理 —— 已真实实现

- `build_citations`/`_numbered_citations` 输出 `index/document_id/title/publisher/source_url/snippet`。
- 前端 `CitationCard.tsx` 渲染 `citation.index`；BAD_CITE 校验 0/32 错位。
- 可信度：以来源 URL + 文档标题 + 发布单位呈现，无独立"置信分"字段（未实现项，非缺陷）。

## 五、Agent 是否真正调用工具 —— 已真实实现

| 工具 | 类型 | 实现证据 |
| --- | --- | --- |
| `kb_search` / `doc_search` | 只读检索 | `tools/public_tools.py:168/179`（真实查 pgvector） |
| `datetime_now` / `calculate` | 只读 | `public_tools.py:200/215` |
| `info_digest` | 只读摘要 | `public_tools.py:248` |
| 个人任务/通知写工具 | 写操作 | `tools/personal_tools.py`（`confirm_task` + `agent_execution_records`，缺 task_id 返回 409） |
| 执行器 | 隔离事务 | `tools/executor.py`（独立 Session，REQ-TX-05 防死锁） |

- 工具注册：`tools/registry.py`（`TOOL_REGISTRY` + `register_confirmable_action_types`）。
- 工具循环：`tools/runtime.py`；V1.1 起子 Agent 调用透传 `tools/tool_choice`（usage_type=CHAT_SUBAGENT）。

## 六、多 Agent 是否存在真实协作 —— 已真实实现

- `orchestrator.py`：`resolve_plan` 产出 `SINGLE/SEQUENTIAL/PARALLEL`；`_execute_multi_agent` → 子 Agent 真实执行 → Master 单次流式汇总（去重、消歧、统一编号）。
- 计费正确：子 `CHAT_SUBAGENT`（不扣次）+ Master `CHAT`（扣 1 次）；`finished` 聚合全部 token。
- 证据：Q29 `agents=academic,service`、Q30 `agents=service,campus_life`，均为单 H1 连贯答案。

## 七、会话记忆是否正常工作 —— 已真实实现

- `chat/service.py:249 load_recent_messages` 加载最近历史；`wrap_history_messages`（仅包裹用户输入，防注入）。
- 多轮指代：Q18「它→休学」两轮正确（17.5s，≤20s）。
- 长期记忆：`personal/memory_service.py` + `personal_memories` 表。

## 八、是否存在大量伪 AI 实现 —— 未发现

- 全链路均有真实上游调用与落库证据；`grep TODO/NotImplemented` 无未完成的 AI 桩（"TODO"仅为任务分类枚举值）。
- **唯一"模拟"边界**：学生端/教师端业务数据来自 `sim_*` 演示数据集（`is_mock_data=true`），属"业务数据模拟"，不是"AI 能力伪造"。

## 九、AI/Agent 状态汇总

| 能力 | 状态 |
| --- | --- |
| 大模型真实调用 | 已真实实现 |
| 知识库解析/切片/向量化 | 已真实实现（36 READY/709+ 切片） |
| RAG 参与回答 + 引用 | 已真实实现 |
| 工具调用（读+写+确认） | 已真实实现 |
| 多 Agent 协作与汇总 | 已真实实现 |
| 会话记忆（短期+长期） | 已真实实现 |
| 真实教务/学工数据接入 | **未实现**（暂用演示数据集） |
| 引用可信度评分 | 未实现（可列为后续增强） |