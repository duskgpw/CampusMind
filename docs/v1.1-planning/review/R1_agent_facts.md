# R1 — Agent 体系代码事实核验（CURRENT_AGENT_ANALYSIS.md 关键断言比对）

- 审计角色：独立代码审计（只读，未修改任何源码/配置/既有文档）
- 比对基线：`docs/v1.1-planning/CURRENT_AGENT_ANALYSIS.md`（100 行，工作区 HEAD `8360b6b`）
- 事实来源：`backend/app` 实际源码（文件名:行号均为当前工作区真实行号）
- 核验方式：静态代码阅读 + 全仓符号检索；**本次未执行任何运行时/端到端实测**，
  涉及运行行为的条目已单独标注「待验证」。
- 「对结论 B 的影响」中，结论 B 指该文档总体裁决：
  「当前 Agent 体系不具备原生 Tool Calling / 上下文接力 / 任务状态机 / 结果验证，
  需在 V1.1 新建六大专业 Agent」。

---

## 一、逐条核验表

| 编号 | 审计断言（文档:行） | 源码事实（文件:行） | 判定 | 对结论B的影响 | 建议修正 |
|---|---|---|---|---|---|
| R1-01 | `AgentRegistryDTO` 只读 `agent_key`/`display_name`/`supported_intents`/`sort_order`/`enabled`，完全丢弃 DB 的 `duty_prompt`、`tool_whitelist`、`model_type`（40 行） | `registry.py:20-28` DTO 仅 5 个字段；`registry.py:58-67` 构造时仅取这 5 个；而 ORM `agent_models.py:29,33,36` 确有 `duty_prompt`/`tool_whitelist`/`model_type`。运行期检索 `tool_whitelist|duty_prompt`（`orchestrator.py`/`skills/`）**零命中** | 一致 | 支持：配置与执行解耦已确证 | 行号可精确为 `registry.py:20-28`（原 21-28 少一行，不影响结论） |
| R1-02 | 管理端 `PATCH /admin/agents/{id}` 修改 `duty_prompt` 对运行时对话「完全不起作用」，各 Skill 使用文件内硬编码提示词（41 行） | `admin_agents_router.py:175-220` 确实可写入 `duty_prompt` 并 `invalidate_cache`（213-214→105-108）；但运行时 Skill 只用硬编码常量：`skills/academic.py:21,33`、`skills/service.py:21,42`、`skills/campus_rag.py:11,40`、`skills/hybrid.py:23`、`skills/general.py:22`，`SkillContext`（`skills/base.py:18-32`）无 `duty_prompt` 字段 | 一致 | 支持 | 无 |
| R1-03 | （隐含）「管理端修改对运行期**零**影响」的泛化表述（40-42 行语境） | `enabled` 直接参与调度过滤（`orchestrator.py:177-178,192-193`）、`sort_order` 决定候选顺序（`registry.py:52`）、`supported_intents` 决定意图可解析性（`registry.py:72-80`）、`display_name` 进入 meta/日志（`orchestrator.py:719-720`），且写后 `invalidate_cache`（`admin_agents_router.py:166,214,246,276`） | 部分不符 | 轻微削弱：需把「零影响」限定为 `duty_prompt`/`tool_whitelist`/`model_type` 三项 | 改为「`duty_prompt`/`tool_whitelist`/`model_type` 三项对运行期零影响；`enabled`/`sort_order`/`supported_intents` 生效」 |
| R1-04 | `skills/__init__.py:54-59` 的 `_SKILL_BY_AGENT_KEY` 硬编码 4 个键，未知键 `get_skill_for_agent()` 返回 `None` 并被 `orchestrator.py:194-196` 跳过，自定义 Agent 无法被调度（42 行） | `skills/__init__.py:54-59` 仅 `campus_qa`/`academic`/`campus_life`/`service` 4 键；`get_skill_for_agent` 82-84 为字典 `get`；`orchestrator.py:194-196` `if skill is not None: items.append(...)` 否则静默丢弃；`SkillRegistry.register`（`base.py:93-94`）仅由包内单例装配（`skills/__init__.py:73-75`），无 DB 驱动注册入口 | 一致 | 支持：动态 Agent 不可执行已确证 | 无（可补一句：连 `general`/`hybrid`/`out_of_scope_private` 也不在键表中，只走 `_SKILL_BY_INTENT` 兜底） |
| R1-05 | `SEQUENTIAL` 用 `for` 依次执行但每个子 Skill 传入**完全相同的 `base_ctx`**，前序输出不传给后序（34 行） | `orchestrator.py:283-295` 仅构造一次 `base_ctx`；`376-381` 循环内每次 `_run_subagent(key, skill, base_ctx)` 同一对象；`448-453` `replace(base_ctx, session=..., gateway=..., retrieved_chunks=chunks)` 未注入前序 `answer`，前序结果直到 `_master_messages`（512-516）才以文本拼接进 Master 消息 | 一致 | 支持：无上下文接力已确证 | 无 |
| R1-06 | `PARALLEL` 用 `asyncio.gather` 并发最多 `MAX_PARALLEL_AGENTS=2`，`_master_merge` 汇总，失败退化 `_deterministic_merge`（33、85 行） | `orchestrator.py:369-374` `asyncio.gather(..., return_exceptions=True)`；`214-215` `items[:MAX_PARALLEL_AGENTS]`，`52` `MAX_PARALLEL_AGENTS = 2`；`465-497` Master 汇总，异常→`_deterministic_merge`（521-529）；成功子 Agent <2 时直接返回唯一答案并置 `PARTIAL`（403-412） | 一致 | 支持 | 无 |
| R1-07 | `POST /admin/agents/{id}/test` 仅检查 `if agent.enabled:` 即返回「Agent 配置有效，可参与调度」，未做模型或 Skill 探测（43 行，定位 285-311） | `admin_agents_router.py:285-311`；`297-302` 仅 `if agent.enabled` → `success=True, message="Agent 配置有效，可参与调度"`，`else` 返回「已禁用」；`latency_ms` 取 `time.perf_counter()` 差值（295,300），无任何上游/DB/Skill 探测 | 一致 | 支持：探测形同虚设已确证 | 可补注：`latency_ms` 实为本地毫秒级噪声，易被误读为真实连通延迟 |
| R1-08 | `LLMGateway._chat_payload`（491-507）仅传 `model`/`messages`/`stream`/`temperature`/`max_tokens`，不支持 `tools`/`tool_choice`，也不解析 `tool_calls`（25 行） | `gateway.py:491-507` payload 仅 5 类键；非流式响应 `429-434` 只取 `choices[0].message.content`；流式分支仅累加 `delta` 文本（`280-322`）；全文件检索 `tool_calls|tool_choice|tools` **零命中**；`_MAX_ATTEMPTS = 2`（45 行）、`FIRST_PACKET_TIMEOUT_SECONDS = 8.0`（41 行） | 一致 | 支持：无原生 Function Calling 已确证 | 无 |
| R1-09 | `run_builtin_tools(content)`（`chat/service.py:213-232`）在 LLM 调用前用中文关键词与正则匹配原文，命中即 `return`，`if tool_calls < MAX_TOOL_CALLS` 无实际意义（26-27 行） | `service.py:213-232`；`216` `tool_calls = 0` 后从未在路径外自增，`218-223` 日期命中直接 return、`225-229` 数学命中直接 return；`MAX_TOOL_CALLS = 3`（`orchestrator.py:51`，由 `service.py:32` 导入） | 一致 | 支持：单次最多 1 个「伪工具」已确证 | 无（可点明 `tool_calls` 亦无 ReAct/循环语义，纯留痕变量） |
| R1-10 | 内置工具「仅日期与四则运算」（26 行） | `service.py:142-155` AST 白名单含 `Add/Sub/Mult/Div/FloorDiv/Mod/Pow` 与一元正负；`193-210` 归一化 `× ÷ ^ （ ） ，` 并剔除「计算/帮我算/等于」等词；`184-190` 结果上限 `1e15`、幂指数上限 100 | 部分不符 | 极轻微：能力被**低估**（含取模、整除、幂运算），不改变「非 Tool Calling」定性 | 改为「日期时间 + 受限算术表达式（四则/%///幂）」 |
| R1-11 | `kb_search`/`doc_search`/`info_digest` 在白名单中声明但「均不存在独立工具实现」（28 行，定位 `cli.py:73-110`） | 全仓检索仅命中种子与回显：`cli.py:73,85,98,110`（白名单）、`cli.py:110-114`（`info_digest` 仅出现在 duty_prompt 文案）、`admin_schemas`/`admin_agents_router.py:57`（JSONB 回显）。`kb_search` 行为内嵌于 `orchestrator.py:562-590` `_retrieve`，`doc_search`/`info_digest` 无任何函数/路由 | 一致 | 支持 | 补注：同一白名单里的 `datetime`/`calculate` 已由 R1-09 的前置规则部分实现（文档未提及，易被误读为「白名单全部为空转」） |
| R1-12 | 上述工具无权限校验（与 58 行「工具权限控制尚未实现」呼应） | 工具层无任何 ACL/角色判定；`SkillContext` 仅携带 `user` 对象（`base.py:24`）；仅有的边界是会话归属（`service.py:97-104`）、限流/日配额前置（`service.py:240-247`）与知识库 `tenant_id` 过滤（`orchestrator.py:671-680`）；`tool_whitelist` 无读取点 | 一致 | 支持 | 无 |
| R1-13 | 「intent_router 将所有个人查询**一律**拦截到 `OUT_OF_SCOPE_PRIVATE`」（`intent_router.py` + 73 行图注） | 快速通道确实**优先**拦截：`intent_router.py:115-116`（`PRIVATE_HINTS` 50-54 + `_PRIVATE_PATTERNS` 56-66）先于 `117-125` 的其他关键词；命中后 `orchestrator.py:161-166` 强制固定 `OutOfScopePrivateSkill`、不调 LLM（`skills/__init__.py:31-41`）。但：(a) 覆盖有限，如「我的考试安排」「我选了哪些课」不在 `PRIVATE_HINTS`/正则内，会落到 `ACADEMIC_KEYWORDS`（69-74）→ `120-121` 路由 ACADEMIC；(b) `_should_bypass_quick_route`（102-109）在 history 非空且短问句含指代词（`PRONOUN_HINTS` 98）时**跳过**快速通道（157 行），改由 LLM 分类（174-189），无二次隐私兜底；(c) `_parse_intent_output` 只校验 7 类白名单（220-221），不强制隐私语义 | 部分不符 | 削弱（局部）：拦截不具全覆盖性，但「已被路由到该意图时必为固定拒答」成立；结论 B 的「私有业务缺口」仍成立 | 「一律」改为「命中隐私关键词/正则时确定性拦截；指代旁路与未覆盖表述下依赖 LLM 分类，无强兜底」，并建议补全正则/加二次校验 |
| R1-14 | 仅有终态日志，无运行期任务状态机，不支持 `pending→awaiting_confirmation→running→completed/failed/cancelled`，不支持挂起等待确认后恢复（46-48 行） | `agent_models.py:53-92` 仅 `AgentRunLog`，`status` 只有 SUCCESS/PARTIAL/FAILED 语义（`orchestrator.py:280,385,389,410,418`）；全仓检索 `awaiting_confirmation|agent_tasks|task_state` **零命中**；`orchestrator.py:254-262`（超时）、`351-359`（正常/失败）为唯一两次落库入口，每次请求最多 1 条 | 一致 | 支持：无状态机/无确认门控已确证 | 无 |
| R1-15 | 无执行结果验证闭环，Agent 不调用业务写入接口（60-62 行） | `backend/app/modules/chat/**` 检索 `tickets|Ticket` **零命中**，Agent 链路只有知识检索（`orchestrator.py:562-590`）与 LLM 生成（各 `skills/*.py` 单次 `chat_completion_stream`）；`tickets` 模块仅提供人工表单 API，不被编排层调用 | 一致 | 支持 | 无 |
| R1-16 | 重试现状：网关在未吐正文前遇 429/5xx/连接错误/首包 8s 超时切 BACKUP 重试 1 次；ARQ `process_document` 最多 3 次指数退避；Agent/Tool 层无重试（50-54 行） | `gateway.py:41`（首包 8s）、`45` `_MAX_ATTEMPTS = 2`、`115`/`233` 各遍历一次 PRIMARY+BACKUP、`295-311`「已吐 delta 绝不切备用 / 未吐则写 FAILED 后 continue」；`worker.py:23` `max_tries = 3`、`knowledge/tasks.py:147` `raise Retry(defer=2**job_try)`；`orchestrator.py:333-340`（SINGLE 超时/异常仅置 FAILED）、`378-381`（串行子 Agent 异常仅标记）、`456-463`（子 Agent 无重试） | 一致 | 支持 | 无 |
| R1-17 | `derive_plan()`（129-146）仅 `if/elif` 返回固定数组，LLM 只能给 `agents`/`execution_mode`（19 行） | `intent_router.py:129-146` 5 个 `if/elif` + 默认 `[], "SINGLE"`；`18-20` JSON 仅 `intent/rewritten_query/agents/execution_mode`；`223-227` 仅校验 `mode ∈ {SINGLE,SEQUENTIAL,PARALLEL}` | 一致 | 支持 | 无 |
| R1-18 | 7 个 Skill「均继承 `BaseAgentSkill`，内部仅拼装静态 System Prompt + 检索切片 + 单次 `chat_completion_stream()`」，且「**没有环境读写能力**」（11 行） | 继承关系与单次调用属实：`skills/academic.py:1`（1 次）、`campus_life.py`（1 次）、`campus_rag.py`（1 次）、`general.py`（1 次）、`hybrid.py`（1 次）、`service.py`（1 次）、`__init__.py:24-41`（0 次，固定文案）；但「无环境读写」偏强：`SkillContext.session`（`base.py:22`）可执行真实 DB 只读检索，检索实现 `orchestrator.py:562-590`/`653-703`（pgvector + 双状态过滤）以及 `_search_guides` `592-641`（`service_guides` 表） | 部分不符 | 轻微削弱：应是「有只读检索、无写能力」 | 改为「具备受限只读环境访问（知识库/指南表），无任何写操作与 ReAct 循环」 |
| R1-19 | 已具备 7 类意图路由（含指代改写）、Skill 绑定分类过滤检索、XML `<untrusted_campus_docs>` 沙箱、无依据强制拒答、多分支汇总（14-15、98 行） | `intent_router.py:18-26`（7 类白名单）、`97-109`（指代旁路）；`orchestrator.py:567-586`（`knowledge_categories` 优先、`0.58` 强门 `575-579`、全库兜底、`service` 指南回退）；`prompts.py:22-25`（沙箱规则）、`34-37`（无依据拒答指令）、`wrap_untrusted_docs` 由各 Skill 调用（如 `campus_rag.py:40`）；`orchestrator.py:399-427`（Master 汇总/降级） | 一致 | 支持 | 无 |
| R1-20 | 执行日志「独立短事务写 `agent_run_logs`（`task_id` 随机、`message_id` 恒 None）」`orchestrator.py:728-730`（48、88 行） | `orchestrator.py:723-741` `async with SessionLocal() as log_session` 独立事务；`728` `task_id=uuid.uuid4()`、`730` `message_id=None`（该字段从未赋值）；失败仅 `logger.warning` 不阻断（743-744） | 一致 | 支持 | 无 |
| R1-21 | 有限自主常量 `TASK_TIMEOUT=30s`、`AGENT_TIMEOUT=20s`、`MAX_PARALLEL=2`（98 行） | `orchestrator.py:48-52` 四常量齐备：`MAX_AGENT_ROUNDS=3`、`AGENT_TIMEOUT_SECONDS=20`、`TASK_TIMEOUT_SECONDS=30`、`MAX_TOOL_CALLS=3`、`MAX_PARALLEL_AGENTS=2`；`240` 整任务 `asyncio.timeout`、`318`/`456`/`476` 单 Agent 超时；但 `MAX_AGENT_ROUNDS` **仅作 `items[:3]` 列表截断**（217 行），并不构成轮次循环 | 一致（附注） | 支持，但需防误读 | 明确「`MAX_AGENT_ROUNDS` 为候选截断，非 ReAct 轮次上限」 |
| R1-22 | 漏报：文档未说明 `run_builtin_tools` 产出会注入各 Skill 的 system prompt | 注入链路：`service.py:380` → `orchestrator.py:293,235` → `skills/base.py:31` → `academic.py:38-39`、`service.py:47-48`、`campus_rag.py:46-47`、`hybrid.py:32-33`、`general.py:24-26` | 待验证（信息缺失，非事实错误） | 不影响结论方向；补全后「前置规则注入」链条更完整 | 在第 4 条补一句：工具结果以 `<tool_results>` 文本注入 system prompt，由模型「自觉」采用 |
| R1-23 | 漏报：文档未描述 `resolve_plan` 的禁用过滤与降级分支 | `orchestrator.py:177-206`：`intent.agents` 优先（180-181）→ 注册表非空且候选被禁用则强制降级 `general`（198-202，注释明示不得复活被禁 Skill）→ 注册表为空才按意图兜底（203-206）；`212-217` 按模式截断（SINGLE→1、PARALLEL→2、其他→3） | 待验证（信息缺失，非事实错误） | 不影响结论；但该分支是「DB 启停控制」真实生效的证据，建议保留 | 在图/表补「启用列表非空 → 全禁用则降级 GENERAL」分支 |
| R1-24 | 「调度中心完全不感知用户角色（STUDENT vs TEACHER），也无法路由个人私有业务」（44 行） | 路由与权限确实不读取角色（`intent_router.py` 无 role 参与；`orchestrator.py` 无 role 判定）；但 `SkillContext.user` 携带完整 `User` ORM 对象（`base.py:24`，`orchestrator.py:286`），角色字段在上下文中**可用**，只是未被用于调度/鉴权 | 部分不符 | 轻微削弱：应表述为「角色未参与调度与工具鉴权」 | 改为「不基于角色路由/鉴权（role 仅在上下文中透传）」，并保留「私有业务无法路由」不变 |

---

## 二、统计

| 判定 | 条数 | 编号 |
|---|---|---|
| 一致 | 17 | R1-01、R1-02、R1-04、R1-05、R1-06、R1-07、R1-08、R1-09、R1-11、R1-12、R1-14、R1-15、R1-16、R1-17、R1-19、R1-20、R1-21 |
| 部分不符 | 5 | R1-03、R1-10、R1-13、R1-18、R1-24 |
| 不成立 | 0 | — |
| 待验证 | 2 | R1-22、R1-23（均为「漏报/信息缺失」，非事实错误；本次为静态只读审计，未运行验证） |

合计 24 条。**8 项指定核验清单（①DTO 字段 ②硬编码键 ③SEQUENTIAL 上下文 ④test_agent 假成功 ⑤gateway tools 协议 ⑥run_builtin_tools ⑦意图拦截 ⑧状态机/确认/验证/重试）全部逐条落到源码证据，无一项方向性反转。**

## 三、结论（≤200 字）

8 项核心断言中 6 项与源码完全一致：无原生 Tool Calling、无上下文接力、
无任务状态机与确认门控、无写后验证、test_agent 仅判 enabled、自定义 Agent 不可调度，
均属实不夸大。5 处措辞需修正：隐私拦截「一律」、Skill「无环境读写」、管理端「零影响」、
工具「仅四则运算」、角色「完全不感知」；3 处漏报需补：`<tool_results>` 注入链路、
datetime/calculate 已被前置规则部分实现、启用列表降级路径。
结论 B（需新增原生 Tool Calling 与状态化执行）成立，无需下修优先级。