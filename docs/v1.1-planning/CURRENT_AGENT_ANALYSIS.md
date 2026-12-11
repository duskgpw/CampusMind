# CampusMind 现有 Agent 架构深度审计 (`CURRENT_AGENT_ANALYSIS.md`)

- **审计准则**：严格依据源码实证评估（`intent_router.py`、`agents/orchestrator.py`、`agents/registry.py`、`agents/admin_agents_router.py`、`skills/*.py`、`chat/service.py`、`ai_gateway/gateway.py`、`cli.py`），绝不把普通函数调用或静态提示词切换包装成已实现的多 Agent 协作。
- **修订记录（2026-12-11，R2 整改）**：依据 `review/V1.1_INDEPENDENT_REVIEW_DIFF.md` §2.2/§2.3（D-01~D-07、L-01~L-06）与 `V1.1_BLOCKER_RESOLUTION_MATRIX.md` G-20 修订：修正 D-01/D-02/D-03/D-04/D-05 五处绝对化表述，补齐 L-01/L-02/L-03/L-04 四处漏报，并新增第四节「独立复核补漏」集中登记。**结论方向（需新增原生 Tool Calling 与状态化执行）不变**；未运行时实测项一律标注「未验证/待验证」。

---

## 一、十大核心问题逐项裁决

### 1. 当前是否存在真正的 Agent？
**结论：否（尚未形成真正意义上的自主 Agent，本质是“混合意图分类器 + 固定 RAG 管道 + 提示词模板路由”）。**
- 源码证据：`backend/app/modules/chat/skills/*.py` 中的 7 个 Skill（`CampusRagSkill`、`AcademicSkill`、`CampusLifeSkill`、`ServiceSkill`、`HybridSkill`、`GeneralSkill`、`OutOfScopePrivateSkill`）均继承自 `BaseAgentSkill`，内部仅执行“拼装静态 System Prompt + 拼装检索切片 + 单次调用 `ctx.gateway.chat_completion_stream()`”，没有感知-规划-行动-观察（ReAct）循环。**环境能力口径（D-03 修正）**：`SkillContext.session`（`skills/base.py:22`）可执行真实**只读**检索（`orchestrator.py:562-641,653-703`，含 pgvector 双状态过滤与 `service_guides` 表），故应表述为「具备受限只读环境访问，**无任何写操作**、无 ReAct 循环」，而非「没有环境读写能力」。

### 2. 是否只是普通 LLM 对话？
**结论：比“纯直连大模型对话”更进一步，属于“受控 RAG + 意图路由编排流水线”，但核心推理仍为单轮 Prompt-Response 生成。**
- 相比普通对话，系统已具备：7 类意图路由（含多轮指代改写）、按 Skill 绑定知识分类的过滤检索、XML 防注入沙箱（`<untrusted_campus_docs>`）、无依据强制拒答指令、以及多分支汇总。但每次执行对子任务仅发起 1 次 LLM 流式生成，不具备多轮工具决策能力。

### 3. 是否具有任务规划能力？
**结论：部分实现（仅具备浅层“意图 → 静态 Agent 列表”路由映射，不具备复杂多步任务拆解与动态规划能力）。**
- 源码证据：`intent_router.py:129-146` 的 `derive_plan()` 仅通过 `if/elif` 按意图与关键词返回固定数组（如 `SERVICE_GUIDE` 且含教务关键词则返回 `(["academic", "service"], "SEQUENTIAL")`）；LLM 分类器仅可选输出 `agents` 列表与 `execution_mode`。
- 系统无法将“根据我的课表、考试安排和复习资料制定未来 7 天每天 2 小时避开上课时间的复习计划”拆解为“查档案 → 查课表 → 查考试 → 检索个人资料 → 冲突检测 → 生成预览 → 待确认 → 写任务和日程”等有依赖关系的执行步骤。

### 4. 是否具有工具调用能力？
**结论：极弱 / 部分实现（仅存在前置于 LLM 的确定性正则拦截，不存在 LLM 驱动的 Tool Calling）。**
- 源码证据：
  1. `LLMGateway._chat_payload`（`gateway.py:491-507`）仅传递 `model`、`messages`、`stream`、`temperature`、`max_tokens`，**完全不支持 OpenAI `tools` / `tool_choice` 参数，也未解析响应中的 `tool_calls`**。
  2. 所谓的内置工具 `run_builtin_tools(content)`（`chat/service.py:213-232`）是在 LLM 调用前通过中文关键词列表（`_DATETIME_HINTS`）和正则（`_extract_math_expr`）直接匹配用户输入原文，执行 `get_current_datetime()` 或受限算术表达式 `safe_calculate()`，并将 `<tool_results>...</tool_results>` 塞入 System Prompt。**能力口径（D-04 修正）**：AST 白名单（`service.py:142-155`）含 `Add/Sub/Mult/Div/FloorDiv/Mod/Pow` 与一元正负，结果上限 `1e15`、幂指数上限 100（`184-190`），并做 `× ÷ ^ （ ） ，` 归一化与「计算/帮我算/等于」等词剔除（`193-210`），故为「日期时间 + 受限算术表达式（含 `%`/`//`/`**`）」，不应称「仅四则运算」——该表述属**低估**。**注入链路（L-01 补漏）**：`service.py:380` → `orchestrator.py:235,293` → `skills/base.py:31` → 5 个 Skill 的 system prompt（`academic.py:38-39`、`service.py:47-48`、`campus_rag.py:46-47`、`hybrid.py:32-33`、`general.py:24-26`），工具结果以**纯文本**注入并由模型「自觉」采用，无结构化约束。
  3. 函数内虽写了 `if tool_calls < MAX_TOOL_CALLS`（`MAX_TOOL_CALLS = 3`），但命中第一个条件就立即 `return`（第 220、229 行），**无法在单次请求中连续调用多个工具**。
  4. `cli.py:73-110` 种子在 `tool_whitelist` 中声明的 `kb_search`、`doc_search`、`info_digest` **在代码库中均不存在独立工具实现**（`kb_search` 实际硬编码在 `orchestrator._retrieve` 内；`info_digest` 完全不存在）。**L-02 补漏**：同一白名单内的 `datetime`/`calculate` 已被第 2 条所述前置规则**部分实现**（`chat/service.py:213-232`、`cli.py:73-110`），故现状是「3 项空转 + 2 项以非 Tool Calling 方式部分可用」，不应概括为「白名单全部为空转」。

### 5. 是否支持多个 Agent 协作？
**结论：部分实现（支持多分支并发/串行汇总，但不具备真正的上下文接力与状态协同）。**
- 源码证据（`orchestrator.py:366-428`）：
  - **真并发汇总（`PARALLEL`）**：通过 `asyncio.gather` 并发执行最多 `MAX_PARALLEL_AGENTS=2` 个子 Skill，再由 `_master_merge` 调用 LLM 将多个子回答整合为一份单一 H1 的回答（失败时退化为 `_deterministic_merge`）。
  - **伪顺序协作（`SEQUENTIAL`）**：`orchestrator.py:376-381` 虽然用 `for` 循环依次执行 `plan.items`，但**每个子 Skill 传入的是完全相同的 `base_ctx`**！前一个 Agent（如 `academic`）的输出结果**并没有传递给下一个 Agent（如 `service`）**作为上下文或输入，两者各自独立检索与回答后，再一起交给 `_master_merge` 拼接汇总。本质上只是“串行执行的多分支独立分析 + 最终汇总”，而非真正的前后接力协作。

### 6. 是否具有 Agent 调度中心？
**结论：部分实现（具备基础编排骨架，但动态配置能力与真实调度解耦）。**
- 已实现：`AgentRegistryService`（DB 表 `agent_registry` + 租户级缓存 + 启停控制）、`AgentOrchestrator`（意图解析、降级 `GENERAL`、超时控制、执行日志）。
- **发现的严重脱节问题**：
  1. `AgentRegistryDTO`（`registry.py:20-28`）只读取 `agent_key`、`display_name`、`supported_intents`、`sort_order`、`enabled`，**完全丢弃了 DB 中的 `duty_prompt`、`tool_whitelist`、`model_type`**（ORM 三列确实存在：`agent_models.py:29,33,36`）。
  2. 管理端通过 `PATCH /admin/agents/{id}` 修改 `duty_prompt`（职责提示词）对运行时对话**不起作用**，各 Skill 全部使用文件内硬编码提示词（如 `_ACADEMIC_PROMPT`；`skills/academic.py:21,33`、`skills/service.py:21,42`、`skills/campus_rag.py:11,40`、`skills/hybrid.py:23`、`skills/general.py:22`）。**D-01 修正（限定范围）**：零影响的仅是 `duty_prompt`/`tool_whitelist`/`model_type` **三项**；`enabled` 参与调度过滤（`orchestrator.py:177-178,192-193`）、`sort_order` 决定候选顺序（`registry.py:52`）、`supported_intents` 决定意图可解析性（`registry.py:72-80`）、`display_name` 进入 meta/日志（`orchestrator.py:719-720`），四者**真实生效**且写入后 `invalidate_cache`（`admin_agents_router.py:166,214,246,276`）。原「管理端修改对运行期零影响」属夸大。
  3. 管理端通过 `POST /admin/agents` 新增自定义 Agent（自定义 `agent_key`）**无法被调度执行**——`skills/__init__.py:54-59` 的 `_SKILL_BY_AGENT_KEY` 硬编码了 4 个键（`campus_qa`/`academic`/`campus_life`/`service`），未知键调用 `get_skill_for_agent()` 返回 `None` 并被 `orchestrator.py:194-196` 跳过。
  4. `POST /admin/agents/{id}/test`（`admin_agents_router.py:285-311`）仅检查 `if agent.enabled:` 就返回 `"Agent 配置有效，可参与调度"`，未做任何模型或 Skill 探测。
  5. **D-05 修正**：调度中心**不基于角色做任何路由或工具鉴权**（`intent_router.py` 无 role 参与，`orchestrator.py` 无 role 判定），也无法路由个人私有业务；但角色并非「完全不感知」——`SkillContext.user` 携带完整 `User` ORM 对象（`skills/base.py:24`、`orchestrator.py:286`），角色字段在上下文中**可读并已透传**，只是未被用于调度/鉴权。

### 7. 是否具有执行状态管理？
**结论：极弱（仅有终态日志记录，无运行期任务状态机）。**
- 源码证据：唯一持久化记录为 `agent_run_logs`（`SUCCESS` / `PARTIAL` / `FAILED`），且只在 `execute()` 结束或超时后写入一次。系统没有任务实体表，不支持 `pending -> awaiting_confirmation -> running -> completed / failed / cancelled` 状态流转，不支持中途挂起等待用户确认后恢复执行。另外，`orchestrator.py:728-730` 中 `task_id=uuid.uuid4()` 为孤立随机值，`message_id` 恒为 `None`。

### 8. 是否具有失败重试机制？
**结论：部分实现（仅存在于网关通信层与文档异步队列，Agent 编排与工具层无重试）。**
- `LLMGateway` 在未吐出任何正文 delta 前遇到 429/5xx/连接错误/首包 8s 超时，会切 `BACKUP` 重试 1 次。
- ARQ `process_document` 支持最多 3 次指数退避重试。
- `AgentOrchestrator` 对子 Agent 超时（`AGENT_TIMEOUT_SECONDS=20`）或异常**不重试**，直接标记该分支失败并触发 `PARTIAL` 降级或整任务 `FAILED`。

### 9. 是否具有工具权限控制？
**结论：尚未实现。**
- `agent_registry.tool_whitelist` 仅作为 JSONB 字段被存储与前端展示，没有任何工具注册表读取它，也没有基于 Agent 白名单或基于用户角色（STUDENT/TEACHER/ADMIN）的工具调用拦截与参数所有者强绑定机制。

### 10. 是否能够验证实际执行结果？
**结论：尚未实现。**
- 当前系统只有文本问答与工单手动表单提交，Agent 不会调用业务写入接口，也没有任何“执行前检查 → 受控写入 → 写后数据库状态回查验证 → 凭真实结果回复用户”的验证闭环。

---

## 二、现有 Agent 架构图

```mermaid
flowchart TD
    UserInput["用户输入 + 最近4轮历史 + guide_context_id?"] --> Precheck["前置校验: 会话归属 + Redis 限流 + 日配额"]
    Precheck --> Router{"route_intent()<br/>规则快速通道 / LLM 7分类"}

    Router -- "OUT_OF_SCOPE_PRIVATE<br/>(命中隐私词典/正则)" --> OOS["确定性拦截 Skill<br/>直接输出固定拒答文本 (不调LLM)<br/>注: 指代旁路/词典未覆盖表述改由LLM分类, 无二次兜底"]
    Router -- "GENERAL" --> Gen["GeneralSkill<br/>通用大模型流式生成"]
    Router -- "CAMPUS_RAG / ACADEMIC /<br/>CAMPUS_LIFE / SERVICE_GUIDE / HYBRID" --> Plan["AgentOrchestrator.resolve_plan()<br/>查 agent_registry enabled 列表<br/>映射硬编码 _SKILL_BY_AGENT_KEY"]

    Plan --> Tools["run_builtin_tools()<br/>前置正则/关键词匹配 (日期时间 + 受限算术表达式: 取模/整除/幂)<br/>命中首个即返回, 结果以 &lt;tool_results&gt; 文本注入"]
    Tools --> ExecBranch{"计划内 Skill 数量?"}

    ExecBranch -- "1 个 (SINGLE)" --> SingleRet["分类优先检索 + 0.58质量门 + 全库兜底"]
    SingleRet --> SingleSkill["Skill.handle() 单次流式生成<br/>(忽略 DB duty_prompt)"]

    ExecBranch -- ">=2 个 (SEQUENTIAL 串行 / PARALLEL 并发<=2)" --> MultiSub["各自独立执行 _run_subagent()<br/>注: SEQUENTIAL 不传递前序输出!<br/>独立检索 + 子Skill生成 (max_tokens<=320, CHAT_SUBAGENT)"]
    MultiSub --> Merge{"成功子Agent >= 2?"}
    Merge -- "是" --> Master["Master LLM 汇总 (_master_merge)<br/>max_tokens<=800, 统一 citations<br/>(失败退化 _deterministic_merge)"]
    Merge -- "否" --> DirectSub["直接返回唯一成功子回答 (PARTIAL)"]

    OOS & Gen & SingleSkill & Master & DirectSub --> Log["独立短事务写 agent_run_logs<br/>(task_id随机, message_id恒None)"]
    Log --> SSE["输出 SSE done 帧 + 落库 assistant Message"]
```

---

## 三、能力成熟度分层清单

| 分类 | 具体能力项 | 代码证据 |
|---|---|---|
| **已实现能力** | 1. 7 类混合意图路由（快速通道 + LLM + 多轮指代旁路；**隐私拦截为命中词典/正则时确定性拒答，非全覆盖**）<br>2. DB 级 Agent 启停注册表与缓存失效（`AgentRegistryService`）：`enabled`/`sort_order`/`supported_intents`/`display_name` 真实生效，**启用列表非空但候选全禁用时强制降级 `general`**（`orchestrator.py:198-206`，L-03 补漏）<br>3. 有限自主超时与数量边界（`TASK_TIMEOUT=30s`、`AGENT_TIMEOUT=20s`、`MAX_PARALLEL=2`；**`MAX_AGENT_ROUNDS=3` 仅作 `items[:3]` 候选截断，非 ReAct 轮次**，`orchestrator.py:48,217`，L-04 补漏）<br>4. 分类优先 + 质量门 + 全库合并 + `ServiceGuide` 兜底检索<br>5. XML `<untrusted_campus_docs>` 沙箱与按文档聚合 1:1 引用溯源<br>6. Master 多分支汇总（单 H1 去重）与确定性降级拼接<br>7. 独立短事务 `agent_run_logs` 持久化（异常不丢失） | `intent_router.py`<br>`registry.py`<br>`orchestrator.py`<br>`prompts.py`<br>`skills/*.py` |
| **部分实现能力** | 1. 多 Agent 协作（并发汇总可用，但 `SEQUENTIAL` 未传递前序结果）<br>2. 动态 Agent 调度（仅能开关 4 个内置业务 Skill；**`duty_prompt`/`tool_whitelist`/`model_type` 三项未生效，`enabled`/`sort_order`/`supported_intents` 生效**；自定义 Agent 不可执行）<br>3. 内置工具调用（**日期时间 + 受限算术表达式（含 `%`/`//`/`**`）**的前置规则匹配，结果以 `<tool_results>` 文本注入 5 个 Skill 的 system prompt；非 Function Calling）<br>4. 故障重试与容灾（仅网关与 ARQ 层有，Agent/Tool 层无）<br>5. 会话记忆（仅当前会话近 4 轮消息） | `orchestrator.py:376-381`<br>`registry.py:20-28`<br>`skills/__init__.py:54-59`<br>`chat/service.py:213-232` |
| **需要新增能力** | 1. **LLM 原生 Tool Calling 引擎**：`LLMGateway` 支持 `tools`/`tool_calls` 与多轮推理-执行循环（ReAct）<br>2. **ToolRegistry 与运行时权限校验**：工具白名单强校验 + 基于用户角色/身份的后端授权与参数绑定<br>3. **状态化任务生命周期与确认门控**：`pending -> awaiting_confirmation -> running -> completed/failed/cancelled` 状态机与幂等键<br>4. **执行结果回查验证**：写工具落库后二次核验数据库状态，严禁大模型虚构成功<br>5. **V1.1 六大专业 Agent 体系**：`Personal Assistant` / `Student` / `Teacher` / `Knowledge`（含个人+公共联合检索）/ `Task Planning` / `Business Execution`<br>6. **上下游数据对接**：连接个人档案、个人偏好/记忆、个人私有知识库、模拟校园业务库 | V1.1 需新建与局部重构（见 `V1.1_TARGET_ARCHITECTURE.md`） |
---

## 四、独立复核补漏登记（L-01~L-06）

> 依据 `review/V1.1_INDEPENDENT_REVIEW_DIFF.md` §2.3。以上正文已就地补入下列前四项；后两项属契约/DB 维度，已分别在 `PROJECT_AUDIT.md` 与 `CURRENT_ARCHITECTURE.md` 对应条目修订。判定：均为「信息缺失/漏报」，**非事实错误，不影响结论方向**。

| 编号 | 补漏内容 | 代码证据 | 本文件落点 |
|---|---|---|---|
| L-01 | 工具结果以 `<tool_results>` 文本注入 5 个 Skill 的 system prompt | `chat/service.py:380` → `orchestrator.py:235,293` → `skills/base.py:31` → `academic.py:38-39`、`service.py:47-48`、`campus_rag.py:46-47`、`hybrid.py:32-33`、`general.py:24-26` | 第 4 题第 2 条 |
| L-02 | `tool_whitelist` 中 `datetime`/`calculate` 已被前置规则部分实现，非「全部空转」 | `chat/service.py:213-232`、`cli.py:73-110` | 第 4 题第 4 条 |
| L-03 | 启用列表非空而候选全禁用时，存在强制降级 `general` 的兜底分支（DB 启停真实生效的证据） | `orchestrator.py:198-206` | 第 6 题「已实现」、第三节能力清单 |
| L-04 | `MAX_AGENT_ROUNDS` 实为候选列表截断，不构成 ReAct 轮次循环 | `orchestrator.py:48,217` | 第三节能力清单 |
| L-05 | `role_applications` 字段清单漏列 `review_comment`/`reviewed_at` | `users/models.py:66-67`、迁移 `0001:79-80` | 见 `PROJECT_AUDIT.md` 第二部分 #3 |
| L-06 | `get_client_ip` 未复用仅限 `knowledge`/`ai_gateway` 两处，其余 5 个模块已复用 | `common/deps.py:28-38`；`knowledge/admin_router.py:43-44`、`ai_gateway/admin_router.py:21-22` | 见 `PROJECT_AUDIT.md` #4/#11/#14、`CURRENT_ARCHITECTURE.md` 第五节 |

**未验证边界**：本文件全部结论来自静态代码阅读与全仓符号检索，**未执行任何运行时/端到端实测**；真实模型端到端、异构主备容灾、`npm run build`、32 题评测均**未验证**，不得据此宣称「已实现/已验证」。
