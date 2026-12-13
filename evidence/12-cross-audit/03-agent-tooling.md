# T3 Agent 与工具执行独立审计

> 审计员：T3（Agent/工具执行审计员）｜审计方式：只读静态审计（不修改源码/配置/数据、不运行 pytest、不调用真实模型）
> 审计日期：2026-12-12

## 范围与基线

| 项 | 值 |
|---|---|
| 当前 HEAD | `a990364`（工作区另有 `328a77f` docs 提交，源码未变） |
| 第一轮审计基线 | `a0bed5e`，结论见 `docs/v1.1-planning/PROJECT_AUDIT.md` #8/#9/#10/#13、`CURRENT_AGENT_ANALYSIS.md`、`evidence/11-project-audit/04_AI与Agent实现情况盘点.md`、`docs/v1.1-planning/review/V1.1_INDEPENDENT_REVIEW_DIFF.md` |
| 审计文件 | `chat/intent_router.py`、`chat/service.py`、`chat/router.py`、`chat/schemas.py`、`chat/agent_models.py`、`chat/agents/{orchestrator,registry,admin_agents_router,admin_schemas,seed_agents}.py`、`chat/skills/*.py`、`chat/tools/{runtime,registry,executor,public_tools,personal_tools}.py`、`ai_gateway/gateway.py`、`personal/{task_service,task_router,schedule_service}.py`、`quotas/service.py`、相关 tests |
| 证据标注 | 【代码证据｜行号】= 本轮直读源码；【推测】= 未运行验证的静态推理；【运行证据】= 引用历史报告/历史验收，非本轮实测 |

**本轮判定口径（A~E）**：A=已真实修复；B=部分修复（存在残余缺口）；C=未修复；D=本轮新发现问题；E=设计保留（仅提示，不计缺陷）。

---

## 一、意图路由与隐私边界

### 1.1 混合分类链路（真实存在）

`route_intent` 的判定顺序为：**scene 六场景规则 → 写动作规则 → SIM 个人模拟词 → 关键词快速通道（含 PRIVATE）→ LLM 轻量分类（INTENT_ROUTER，不占 CHAT 额度）→ 兜底 GENERAL**。【代码证据｜intent_router.py:335-392】

- 关键词快速通道 `quick_route`：`scene → write_action → sim → PRIVATE_HINTS/_PRIVATE_PATTERNS → 校园词×指南词 → ACADEMIC → CAMPUS_LIFE → CAMPUS_RAG`。【代码证据｜intent_router.py:289-312】
- LLM 分类输出经 `_parse_intent_output` 容错解析，intent 必须命中 7 类白名单，`rewritten_query`/`agents`/`execution_mode` 可选，非法 mode 置 `None` 后由 `derive_plan` 兜底。【代码证据｜intent_router.py:406-428、315-332】
- 分类失败/非法输出 → 确定性兜底 GENERAL 且只告警不抛异常。【代码证据｜intent_router.py:388-392】
- LLM 分类 usage_type=`INTENT_ROUTER`，不写 CHAT 额度。【代码证据｜intent_router.py:380】

### 1.2 指代消解（真实存在，但存在旁路副作用）

- 最近 4 轮历史以 200 字截断拼入分类 prompt。【代码证据｜intent_router.py:395-403】
- `_should_bypass_quick_route`：history 非空 + 长度 <30 + 含「它/这个/该/那/上面」→ **跳过整个 quick_route**，交 LLM 改写。【代码证据｜intent_router.py:152-164、355】
- 副作用（见 AGT-06）：PRIVATE 判定位于 `quick_route` 内部，被旁路后**隐私正则不再执行**，隐私拦截从"确定性"退化为"依赖 LLM 分类正确性"。【代码证据｜intent_router.py:301-302 在 quick_route 内；355 为旁路点】

### 1.3 六场景确定性路由

`scene_route` 实际有 **5 组判定 / 6 个返回分支**（学习计划按是否"写入日程"拆成 2 个分支，后者追加 `business_execution` 形成 SEQUENTIAL）：个人资料×缺材料对照、个人知识库、偏好/记忆、教师"未交作业名单"、课表规避式计划（生成 / 生成+写入）。【代码证据｜intent_router.py:168-237】

- 六场景路由均返回 `route_source="rule"`，并在 SSE `meta.route_source` 透出。【代码证据｜intent_router.py:179/191/200/211/228/235；service.py:375-377】

### 1.4 PRIVATE_HINTS 隐私拒答（D-02 判定）

| 检查点 | 结论 | 证据 |
|---|---|---|
| 隐私词/正则拦截 | 存在，且扩到 2 条正则（"我的+成绩/绩点/课表/余额/档案/学籍/密码"、"查一下/查查+我+…实体"） | intent_router.py:103-119 |
| 拦截后是否绕过编排去调模型 | 否：`resolve_plan` 对 `OUT_OF_SCOPE_PRIVATE` 强制固定 `OutOfScopePrivateSkill`，即使注册表非空也不降级 GENERAL | orchestrator.py:220-228；skills/__init__.py:44-61（该 Skill 只 yield 固定文案，不调模型） |
| 生产前置条件 | 命中即 `intent_type=OUT_OF_SCOPE_PRIVATE`（白名单内），与 GENERAL 保护分支互斥 | intent_router.py:301-302；orchestrator.py:230-242 |
| SIM 词是否吞掉真实隐私 | 否："我的课表/模拟成绩"等 12 个 SIM 词是授权模拟业务，`sim_route` 不匹配"我的成绩/GPA 排名/余额/教务密码" | intent_router.py:51-74、271-286；tests/test_v11_intent_boundary.py:39-83 |
| **残余旁路 1**：多轮指代词 | **存在**：短问句含指代词 → 跳过 quick_route → 隐私正则不执行，最终由 LLM 决定是否给 `OUT_OF_SCOPE_PRIVATE` | intent_router.py:157-164、355（AGT-06） |
| **残余旁路 2**：scene 先于 PRIVATE | **存在**：`scene_route` 在 `route_intent` 首行执行，命中"我的资料/个人资料/我上传的/自述草稿"等即返回 knowledge_agent/personal_assistant，不再进入 PRIVATE 判定 | intent_router.py:182-192、346-348（AGT-06） |
| **残余旁路 3**：SIM 优先于 PRIVATE | **设计如此且不构成泄露**："我的课表"命中 sim → student_agent，其工具只读 `sim_courses/sim_exam/personal_schedules`（`is_mock_data=True`），不触真实私有库 | intent_router.py:274-276；personal_tools.py:474-536、539-581 |
| 数据侧兜底 | 隐私类数据根本不存在表与 handler（无真实成绩/余额工具） | tools/registry.py:112-140 全量白名单无此类工具 |

**D-02 判定：B（部分修复）**。确定性拦截在规则命中路径上已闭环，Skill 层不可绕过；但两条规则优先级/旁路使部分隐私问句改由 LLM 软拦截，无代码级二次校验。

---

## 二、多 Agent 编排真实性（逐项缺口复验）

### 2.1 计划解析与串并行上限

- 计划解析链：PRIVATE 固定拦截 → GENERAL 且无 V1.1 键则固定 general → CAMPUS_RAG 且启用 knowledge_agent 则记 `knowledge_agent` 但复用受控 RAG skill → 按 `intent.agents` 逐个解析 → 空 agents 时按注册表 `supported_intents` 解析 → 全空时降级 general。【代码证据｜orchestrator.py:220-312】
- 上限真实生效：`MAX_AGENT_ROUNDS=3`、`MAX_PARALLEL_AGENTS=2`、`AGENT_TIMEOUT_SECONDS=20`、`TASK_TIMEOUT_SECONDS=30`、V1.1 入口 45s。【代码证据｜orchestrator.py:62-66、297-306、386-421】
- 每个子 Agent 用独立 `SessionLocal` + 独立 `LLMGateway`，子调用 `usage_type=CHAT_SUBAGENT`（不扣用户次数），子 delta 不直发前端（单次 Master 汇总）。【代码证据｜orchestrator.py:121-173、626-669】

### 2.2 缺口复验表

| 第一轮缺口 | 本轮判定 | 关键证据 |
|---|---|---|
| **SEQUENTIAL 不传递前序输出** | **B 部分修复** | 编排层已实现 `prior_outputs` 累积：第 N 步 `replace(base_ctx, prior_outputs=dict(prior_outputs))`，只在前序非空时替换【orchestrator.py:548-565】；但**只有 `ConfigurableToolSkill` 消费**该字段（注入"前序协作者核查结果"段）【configurable.py:218-223】，`SkillContext.prior_outputs` 定义见 base.py:33-35；`academic/service/campus_life/campus_rag/hybrid` 五个内置 Skill 的 `build_messages` **未读取 prior_outputs**（grep 全仓仅 base.py/configurable.py/orchestrator.py 命中）。而 `derive_plan` 对 SERVICE_GUIDE/ACADEMIC/CAMPUS_LIFE 仍输出 V1.0 旧键（`["academic","service"]`/`["academic"]`/`["campus_life"]`），旧键经 `get_skill_for_agent` 解析到这些内置 Skill【orchestrator.py:332-334】→ **高频串行场景（办事指南 S-06 类）前序输出仍被丢弃**。V1.1 六 Agent（SIM/写动作/scene 路径）串行链路则真实接力（tests/test_v11_agents.py:235-274 用探针 Skill + tests/test_v11_chat_integration.py:218,231 用真实 Skill 双向验证） |
| **自定义 Agent 无法执行** | **A 已修复**（有边界） | `build_skill(dto)`：DB 行有 `tool_whitelist` → `ConfigurableToolSkill`（DB duty_prompt/tool_whitelist/model_type + 内置 knowledge_categories）【skills/__init__.py:164-209】；无白名单 → `DutyPromptSkill` 包装内置/意图兜底 Skill【同上:191-196】；机制上任何新 agent_key 只要 `supported_intents`/白名单合法即可参与调度，且 `resolve_plan` 会按 agents 或 supported_intents 解析【orchestrator.py:260-281】。**边界**：自定义 Agent 若要产出事件/工具需显式白名单，无白名单则退化为无工具的文本 Agent；`agent_registry.allowed_roles` 运行期不生效（AGT-05） |
| **/test 假成功** | **C 未修复** | `POST /agents/{id}/test` 仍只判断 `agent.enabled` 并回填本地 `perf_counter`【admin_agents_router.py:285-311】；测试 `test_agent_connectivity_probe_shape` 只断言 `{success,latency_ms,message}` 形状与 enabled 映射，未校验任何模型/工具连通【tests/test_agents_admin.py:281-302】→ 典型"假成功"用例（见第六节 AGT-03） |
| **网关不支持 tools/tool_calls** | **A 已修复** | `LLMGateway.chat_completion(_stream)` 新增 `tools`/`tool_choice`；`_chat_payload` 仅在 tools 非空时写入（保持旧 5 键形态），`tool_choice` 随 tools 出现【gateway.py:113-176、575-604】；非流式 `_parse_tool_calls` 规范化 `[{id,type,function:{name,arguments}}]`、流式 `delta.tool_calls` 按 index 首片取 id/type/name、arguments 累加、`_finalize_tool_calls` 丢弃无函数名条目【gateway.py:613-716】；`LLMResult.tool_calls` 字段【gateway.py:77-78】。测试用 monkeypatch 边界验证解析与拼接【tests/test_v11_agents.py:376-512】 |
| **run_builtin_tools 前置正则命中即 return** | **E 设计保留（已被取代）** | 前置规则仍为"日期命中即 return、否则尝试数学"（两个确定性工具互斥）【service.py:213-232】；但 LLM Function Calling 闭环已由 ToolRuntime 承担，`<tool_results>` 只剩"确定性兜底注入"语义，不再代表工具能力上限 |
| **无状态机 / 无确认门控** | **A 已修复** | 状态机白名单 `pending→awaiting_confirmation→running→completed/failed`，取消旁路，终态不可逆【task_service.py:41-59、735-745】；确认执行器①~⑥ 在独立事务 + 行锁内完成【executor.py:237-359】 |
| **master merge 是否真实调用模型** | **A 已修复（含降级）** | `_master_merge` 以 `usage_type=CHAT`、`max_tokens<=800` 发起**一次**流式汇总调用，成功即用模型文本，失败/空文本降级 `_deterministic_merge` 并置 `PARTIAL + MASTER_FALLBACK`【orchestrator.py:792-829、613-616】；测试验证子调用 2 次（`CHAT_SUBAGENT` ≤350）+ Master 1 次（≤800）+ token 累加【tests/test_agents.py:881-905】、Master 失败降级【test_agents.py:908-933】 |

### 2.3 registry DTO 字段是否运行期生效

| DTO 字段 | 运行期是否生效 | 证据 |
|---|---|---|
| `duty_prompt` | **是**（单行实时查询，不读列表缓存） | registry.py:135-138；skills/__init__.py:178-189；DutyPromptSkill 注入 ctx（configurable.py:346-366）；tests/test_v11_agents.py:118-149、183-229 |
| `tool_whitelist` | **是**（映射为 `TOOL_REGISTRY.specs()` 并作为 ToolRuntime `allowed_tools`） | configurable.py:173-176、238-239、275；tools/registry.py:80-105 |
| `model_type` | **是**（透传 `chat_completion_stream(model_type=...)`） | configurable.py:165、254-259 |
| `enabled` | **是**（V1.1 键禁用 → 解析返回 None → 跳过/降级） | orchestrator.py:327-331 |
| `supported_intents` | **是**（空 agents 时按此解析候选） | orchestrator.py:271-281 |
| `sort_order` | **是**（列表缓存排序 + resolve 顺序） | registry.py:96-113 |
| `allowed_roles` | **否（未生效）** | DTO 有字段（registry.py:39、56）且 seed 写入（seed_agents.py:27/43/59/74/95/111），但 `ConfigurableToolSkill.__init__` 不接收、`admin_schemas.AgentCreate/Update` 也无该字段（admin_schemas.py:12-23），全仓唯一消费点是 `ToolDefinition.allowed_roles`（runtime.py:386）→ **角色维度授权只在工具级，不在 Agent 级**（AGT-05） |

### 2.4 失败降级

- 单元级：单 Agent 超时/异常 → `FAILED` 或 `PARTIAL`，其余 Agent 继续（多 Agent 分支 `return_exceptions=True` 逐项收集）。【代码证据｜orchestrator.py:543-578】
- 全部子 Agent 失败 → `_MergeOutcome(FAILED)` → 抛 `AiProviderUnavailableError`（chat 层只发 error 帧不写 done）。【代码证据｜orchestrator.py:584-585、533-534；service.py:500-506】
- 整任务超时 → 独立短事务写 FAILED 日志 + 抛错（日志不因主事务回滚丢失）。【代码证据｜orchestrator.py:371-384、1194-1215】
- 执行日志落库独立事务，`result_summary<=500` 且不含正文。【代码证据｜orchestrator.py:1178-1215；agent_models.py AgentRunLog】

---

## 三、Tool Calling / ToolRuntime / 确认执行闭环

### 3.1 工具定义与注册（真实）

- `ToolDefinition` 构造期硬校验：write 必须 `requires_confirmation=True` + 非空 `action_type` + `in_tx_ref`。【代码证据｜tools/registry.py:23-56】
- 公共只读工具 7 个：`kb_search/doc_search/datetime/calculate/info_digest/notices/faqs`（均 kind=read，handler 真实查库/计算）。【代码证据｜public_tools.py:339-443；handler 168-300】
- 个人/业务工具 15 个：6 读（档案/课表/考试/教师档案/授课/班级信息）+ 1 只读草稿（generate_class_notice）+ 8 写（学习计划/个人任务/教学任务/班级通知/报修/奖学金…各自 `*_in_tx`）。【代码证据｜personal_tools.py:1618-1837】
- 读 handler 真实（`get_student_schedule` 联表查 `sim_courses`+`sim_course_enrollments`+`personal_schedules`，返回 `is_mock_data=True`）；写 `*_in_tx` 只 `flush()`：`publish_class_notice_in_tx` 走 `ON CONFLICT DO NOTHING` + 回查 + 收件明细行数校准，`submit_repair_order_in_tx` 生成 `RP-YYYYMMDD-NNNN`（Redis INCR 优先、库内 max+1 兜底）+ 幂等键 + `begin_nested` 重试。【代码证据｜personal_tools.py:474-536、1292-1413、1416-1509】

### 3.2 ToolRuntime（真实执行，身份强绑定）

- 身份只从 `ctx.user` 读取，LLM 入参中的 `user_id/owner_id/student_id/teacher_id/tenant_id/role` 一律丢弃（`IDENTITY_ARG_KEYS`）。【代码证据｜runtime.py:52-54、142-148、190-191】
- 授权三重：注册表存在 **且** 在 `allowed_tools`（缺省 `DEFAULT_AGENT_TOOLS[agent_key]`）**且** `role ∈ ToolDefinition.allowed_roles`，否则 `ok=false + TOOL_PERMISSION_DENIED` 并写 `status=DENIED` 执行记录（脱敏摘要）。【代码证据｜runtime.py:269-290、378-386、463-501】
- READ：`asyncio.ensure_future` 并行、每个调用独立 `SessionLocal`，单调用异常降级 `TOOL_ERROR`，超时保留已完成 + `truncated=True`。【代码证据｜runtime.py:297-329、390-421】
- 上限：`MAX_TOOL_CALLS=3` 截断（`calls[:3]`）、总预算 `V11_TASK_TIMEOUT_SECONDS`。【代码证据｜runtime.py:47、247-251、333-345】
- WRITE：**不执行、不落库**，只产出 `pending_writes {tool_name, action_type, payload, title, preview}`。【代码证据｜runtime.py:331-359、425-442】
- 与 LLM 的粘合在 Skill 层：每轮 `tools` 传入 → 网关返回 `result.tool_calls` → `ToolRuntime.run(...)` → 事件以 `tool_call` 成对（start/end，按输入顺序）透出 → READ 结果合并进 `ctx.tool_results` 并作为 `role=tool` 消息回填 → 最多 `_MAX_TOOL_ROUNDS=4` 轮，末轮或已有 `pending_writes` 时禁发 tools 强制收口；`business_execution` 首轮 `tool_choice="required"`。【代码证据｜configurable.py:48、237-292、114-138】

### 3.3 写操作 → 确认 → 执行 → 写后验证（闭环真实）

- 对话期：`pending_writes` → `PersonalTaskService.create_draft`（`status=awaiting_confirmation` + 43 字符 nonce + canonical hash 幂等键 + `ON CONFLICT DO NOTHING` 回查重复），只写 `personal_tasks`，**不写业务表**，并 yield `confirmation_required{task_id, action_type, nonce, title, preview}`。【代码证据｜configurable.py:296-343；task_service.py:426-508】
- 可确认动作白名单双源统一：`_CONFIRMABLE_ACTION_TYPES` ⊕ `register_confirmable_action_types(...)`（registry → task_service 单向延迟导入）。【代码证据｜task_service.py:77-120；tools/registry.py:148-157】
- 确认执行（`POST /personal/tasks/{id}/confirm` → `build_executor()`）：
  ① 行锁取本人任务 → ② 状态/动作一致 → ③ 注册表反查写工具 → ④ 角色校验（403 + DENIED 记录、任务保持待确认）→ ⑤ nonce 一次性消费 → ⑥ 原文 canonical hash 校验 + overrides 四步（身份字段 400 → 白名单外 422 → 合并重算幂等键）→ `running` → `in_tx` 写业务行（仅 flush）→ 业务引用回填 + `task_id` 回填 → 同事务回查 → 写 COMPLETED 执行记录 → 任务 `completed` → 提交后独立 session 回查 → 成功补写 `verification_passed=true`；失败 `_compensate` 置 `failed + needs_reconciliation=true + verification_passed=false` 并抛 409。【代码证据｜executor.py:237-359、363-451、485-534、536-592、611-683】
- 事务边界严格：执行器自建 `SessionLocal` + `session.begin()`，请求 session 仅占位（`del session`），避免跨会话行锁自死锁。【代码证据｜executor.py:246-263；task_service.py:609-635】
- 审计脱敏：只存 `payload_digest` 前 16 hex + 字段名，业务单号明文（对账需要）。【代码证据｜executor.py:169-189、746-785】

### 3.4 是否真有"状态机 + 恢复"

- 状态机：有，白名单式允许集合 + 终态不可逆 + 手动完成旁路【task_service.py:52-59、735-745】。
- 恢复：**不完整**（AGT-09）。`reap_stale_personal_tasks` 把超时 `running` 直接置 `failed`（`error_message=execution_timeout`），不写 `needs_reconciliation`、不写执行记录，而 `verification_passed` 保持 NULL【task_service.py:788-829】。若进程在"业务行已提交、任务未置 completed"窗口崩溃，重跑会得到 `failed` 任务 + 已存在业务行，**无对账标记**，只能靠人工按 `updated_at/order_no` 比对。
- 幂等：任务级（user_id, idempotency_key 部分唯一）+ 业务级（`business_*` 幂等键 ON CONFLICT 回查首次单号）。【task_service.py:482-508；personal_tools.py:1323-1369、1451-1507】

---

## 四、SSE 与消息持久化

### 4.1 帧协议

| 帧 | 是否真实 | 证据 |
|---|---|---|
| `meta` | 是，含 `user_message_id/intent_type/stage/agents`，可选 `route_source`（有才出现） | service.py:368-378 |
| `citations` | 是，单 Agent 逐次合并去重；多 Agent 用 `_numbered_citations` 保证【资料N】1:1 | orchestrator.py:492-498、897-898；skills/base.py:48-67 |
| `delta` | 是（Skill 流式文本） | orchestrator.py:489-491 |
| `done` | 是，`assistant_message_id/conversation_title/model/finish_reason/is_fallback/usage/remaining_quota/agents_involved` | service.py:433-448 |
| `error` | 是，AppError→业务 code，未预期→`INTERNAL_ERROR`；**不写 done** | service.py:500-513 |
| `tool_call`（双帧 start/end） | 是，成对、按输入顺序、含 `tool_name/ok/summary`（末轮 summary=`pending_confirmation`） | tools/runtime.py:253-267、361-366；configurable.py:278-279；service.py:402-404、490-493 |
| `confirmation_required` | 是，含 `task_id/action_type/nonce/title/preview` | configurable.py:334-343 |

### 4.2 持久化边界

- 用户消息在路由后立即提交（断开不丢提问）；assistant 在完成后统一落库（正文/ citations / model / token）并提交。【代码证据｜service.py:345-356、406-429】
- 断开路径：`asyncio.CancelledError` → `_persist_partial`（先 rollback，再以干净事务落已生成部分，不写 done 帧）。【代码证据｜service.py:495-499、516-552】
- `tool_call` / `confirmation_required` **不进入 parts/citations/finished**（不污染 5 帧持久化语义）。【代码证据｜service.py:490-493、402-404；tests/test_v11_sse_frames.py:66-118】
- `message_id` 回填：orchestrator 优先显式传入，缺省取本会话最新 user 消息（不伪造占位）→ 日志回填真实用户消息 ID。【代码证据｜orchestrator.py:1146-1176；service.py:386-393 未显式传 → 走回退查询】。注：第一轮"message_id 恒 None/指向助手消息"问题口径已变为"回填用户消息 ID"，测试断言真值【tests/test_v11_agents.py:317-351】。
- tool_call 合并显示的**后端依据**：同一 tool_call 的 `start`/`end` 由 runtime 按 `index` 收齐后成对输出（不是边跑边发），前端可按 `tool_call_id/tool_name` 相邻配对合并；`payload`/结果明细不落库。【代码证据｜tools/runtime.py:253-267、361-366】；前端消费点【frontend/src/api/sse.ts:31-40、137-140】。

### 4.3 缺口

- 可选帧不持久化：`Message` 无 `tool_calls`/`confirmation` 字段【chat/schemas.py:44-53；chat/models.py Message】→ 历史会话回看没有工具轨迹，只能经 `personal_tasks`/`agent_execution_records`/`agent_run_logs` 间接还原（AGT-11）。
- `stream=false` 路径（`send_message`）只取 meta/done，**丢弃 tool_call/confirmation_required** → 非流式调用者拿不到 nonce【service.py:574-595】（AGT-07）。
- 断开持久化 `_persist_partial` **无任何测试覆盖**（全仓 tests grep `persist_partial`/`CancelledError` 零命中）→ 第六节列为未覆盖风险。

---

## 五、个人任务 / 日程闭环

| 能力 | 真实性 | 证据 |
|---|---|---|
| 创建手动任务 | 真实写 `personal_tasks`（status=pending，校验标题/分类/优先级/时间窗） | task_service.py:390-424 |
| 创建确认草案 | 真实（canonical hash + nonce + ON CONFLICT 去重 + 回查 duplicate=true） | task_service.py:426-508 |
| 查询/详情 | 真实（本人过滤 + 轨迹最近 N 步 + confirmation 快照 + 截断标记） | task_service.py:279-338 |
| 确认执行 | 真实业务落库（见 3.3） | executor.py:237-359 |
| 取消 | 真实状态流转 `pending/awaiting_confirmation→cancelled` 并清 nonce | task_service.py:562-576 |
| 修改/手动完成 | 真实（终态拒绝；手动完成仅限 pending/awaiting_confirmation） | task_service.py:512-560 |
| 执行记录查询 | 真实（verification_passed 三态 true/false/null + 工具名/状态过滤） | task_service.py:340-386；task_router.py:277-298 |
| 超时回收 | 真实条件 UPDATE + returning，幂等（第二次 0 行） | task_service.py:788-829 |
| 日程 CRUD/冲突检测 | 真实（冲突含个人日程与模拟课程块） | schedule_service.py:147-241、250-355 |
| Skill 侧是否只模拟返回 | **否**：写工具在对话期只产草案，执行必须走 confirm 路由 + 真实事务 | configurable.py:296-343；task_router.py:195-209 |

**结论：A（真实业务闭环）**，但中断恢复语义不完整（AGT-09）。

---

## 六、测试真实性

### 6.1 真检验（有实际执行/状态断言）

| 测试 | 真实性 | 关键断言 |
|---|---|---|
| `test_v11_toolruntime.py`（250 行） | **真**：真实 DB + 真实 handler + 真实并行/超时 | 身份伪造失效（读到本人档案）、DENIED 3 条落库、并行耗时 <1.8×单次且 session 不同、>3 次截断+事件 6 条（:87-250） |
| `test_v11_confirm_executor.py`（454 行） | **真**：经 HTTP + 真实事务验证业务表行/任务状态/记录旗标 | 报修行落库 + `task_id` 回填 + `verification_passed=true` + 摘要不含明文（:128-180）、跨任务幂等复用首单号（:182-232）、in_tx 失败零增长+任务 failed（:235-279）、提交后回查失败 409+needs_reconciliation（:282-327）、overrides 四步顺序 + 幂等键重算（:330-408）、角色拒绝 403+DENIED+任务保持待确认（:411-454） |
| `test_v11_agents.py`（511 行） | **真**（LLM 用 fixtures mock，但断言的是编排/DTO/解析行为） | duty_prompt 实时生效、三级解析、prior_outputs 顺序、`_SubagentGateway` 透传 tools、gateway tool_calls 解析与流式拼接（:118-512） |
| `test_v11_chat_integration.py`（362 行） | **真**（假网关但驱动真实 Skill + 真实 ToolRuntime + 真实 DB 草案） | 3 轮工具循环（读→写→收口）、末轮 tools=None、`confirmation_required` 带真实 action_type/nonce、prior_outputs+授权上下文进 prompt（:90-232） |
| `test_v11_intent_boundary.py`（99 行） | **真**（纯函数，含 _ExplodingGateway 反证不调 LLM） | 12 SIM 词→预期 Agent、隐私词仍 PRIVATE、quick_route 语义不变（:20-99） |
| `test_agents.py` 多 Agent 主体（:881-933） | **真** | Master 只调 1 次、子 Agent ≤350、token 累加、Master 失败降级确定性合并 |

### 6.2 假成功 / 仅 mock / 未覆盖

| 用例 | 问题 |
|---|---|
| `test_agents_admin.py:281-302 test_agent_connectivity_probe_shape` | **假成功**：只校验响应三字段与 `enabled`→`success` 映射，完全覆盖不了"真实连通探测"，使 AGT-03 的伪探测长期绿 |
| `test_v11_sse_frames.py:66-159`（前 3 例） | **仅 mock**：`monkeypatch chat_service._run_chat_pipeline`，断言的是"帧透传与 parts 过滤"这段胶水，不触达编排/工具 |
| `test_v11_sse_frames.py:161-253` | **半 mock**：直走 `_run_chat_pipeline`，但把 `route_intent`/`AgentOrchestrator`/`LLMGateway` 全替换为假实现 → 未验证"真实 orchestrator → 真实 Skill → 真实 ToolRuntime → SSE"的整链 |
| `_persist_partial`（service.py:516-552） | **零覆盖**：无断连/部分持久化测试 |
| `test_v11_agents.py:235-274 test_sequential_prior_outputs_injection_order` | **代表性偏差**：用自定义 `_Probe` Skill 断言 prior_outputs，而真实旧的 `academic/service` Skill 不消费该字段 → 测试通过但 AGT-01 仍存在 |
| `run_builtin_tools` / `run_read_tools` | 未测试/死代码（AGT-08、AGT-10），无回归保护 |
| 额度口径 | 无测试校验"单条消息只消耗 1 次 CHAT 额度"（AGT-04） |

> 【运行证据（历史）】`a990364` 提交信息记录 `261 passed`、阶段5 `260 passed / 14/14 浏览器PASS`；本轮不运行 pytest（T1 独占运行证据），上述测试真实性结论均来自源码直读。

---

## 七、问题清单

| ID | 严重度 | 问题 | 证据 | 第一轮结论 | 本轮 | 建议 |
|---|---|---|---|---|---|---|
| **AGT-01** | 中高 | SEQUENTIAL 前序输出接力只对 `ConfigurableToolSkill` 生效；`derive_plan` 仍把 SERVICE_GUIDE/ACADEMIC/CAMPUS_LIFE 派给 V1.0 旧键（`academic/service/campus_life`），这些内置 Skill 不读 `prior_outputs` → 高频串行链路（办事指南 S-06 类）前序输出仍被丢弃 | intent_router.py:315-331；orchestrator.py:332-334、548-565；configurable.py:218-223；academic.py:39-40 / service.py:48-49（仅 tool_results）；tests/test_v11_agents.py:235-274（探针偏差） | #8-1 未传递前序输出 | B 部分修复 | `derive_plan` 改为输出六 Agent 键（service→knowledge_agent+business_execution 等），或让旧键 Skill 的 `build_messages` 同样消费 `prior_outputs`；补一条"真实旧键 Skill 串行"断言 |
| **AGT-02** | 高（条件性） | 若租户注册表只含 6 个 V1.1 Agent（只跑 `seed_v11_demo`、或旧键被禁用），`resolve_plan` 会把旧键全部过滤 → items 空 → **静默降级 general（无检索、无依据拒答）**，ACADEMIC/CAMPUS_LIFE/SERVICE_GUIDE/HYBRID 主链路失效 | seed_v11_demo 只 upsert 6 行（campus_sim/seed_data.py:863-874；agents/seed_agents.py:15-127）；旧键仅由 `cli init-system` 的 AGENT_SEED 种（cli.py:46-120）；过滤逻辑 orchestrator.py:332-333、287-295 | #8-2/6（降级 general 曾被视作"启停生效的证据"） | D 新发现（需运行验证） | 增加"注册表覆盖度自检/启动告警"；`derive_plan` 与六 Agent 键对齐；补一条"仅 6 Agent 种子下 ACADEMIC 路由 agents≠general"的回归测试 |
| **AGT-03** | 中 | `/agents/{id}/test` 仍为伪探测：只回 `enabled` 与本地耗时，不验证模型配置可达/工具可注册/白名单合法 | admin_agents_router.py:285-311；tests/test_agents_admin.py:281-302 | #8-4 空探测 | C 未修复 | 探测改为：加载该 Agent 的 DTO→`build_skill`→校验白名单工具全在注册表且 role 覆盖 + 可选一次最小 LLM 探活；测试改为断言失败原因枚举 |
| **AGT-04** | 中 | 额度按 `ai_usage_logs` 中 `usage_type='CHAT'` 行数计，而工具循环每轮 + Master 汇总都以 `CHAT` 记账 → **单条消息最多消耗 4~5 次额度**，与"每问 1 次"口径不符（工具轮失败/被截断也计数） | quotas/service.py:117-129；configurable.py:243-260（4 轮 CHAT）；orchestrator.py:808-812（Master=CHAT）；service.py:9-11 注释声称"仅 CHAT SUCCESS 计 1 次" | 第一轮未涉及 | D 新发现 | 工具轮/汇总改用非计数 usage_type（如 `CHAT_TOOL`/`CHAT_MERGE`），或按 `conversation+message` 去重计一次；补额度回归测试 |
| **AGT-05** | 中 | `agent_registry.allowed_roles` 运行期零使用（DTO 有字段、seed 有值、管理端无字段），角色级 Agent 授权不生效：学生可被 SIM "班级通知"路由到 `teacher_agent` 并调用模型，仅在工具层被 `ToolDefinition.allowed_roles` 拦截 | registry.py:39、56；seed_agents.py:43/59/111；admin_schemas.py:12-23；runtime.py:386 | #8-5（D-05 角色未参与调度与工具鉴权） | B 部分修复 | `resolve_plan`/`_resolve_agent_skill` 增加 `user.role ∈ dto.allowed_roles` 判定；`AgentCreate/Update` 暴露 `allowed_roles`；补"学生请求 teacher_agent 被拒并降级"测试 |
| **AGT-06** | 中 | 隐私拦截存在两条软拦截旁路：①含「它/这个/该/那/上面」的短多轮问句跳过整个 `quick_route` → PRIVATE 正则不执行，仅靠 LLM 分类；②`scene_route` 先于 PRIVATE，命中"我的资料/个人资料/我上传的/自述草稿"即走 knowledge_agent | intent_router.py:152-164、355（旁路点）；346-348 与 182-192（scene 优先）；301-302（PRIVATE 在 quick_route 内） | #10/D-02 相关：隐私边界 | B 部分修复（规则路径已闭环，旁路未闭环） | 把 PRIVATE 判定（词表+正则）提到 `route_intent` **最前**并与 SIM 白名单做显式例外；LLM 分类结果再做一次 `_PRIVATE_PATTERNS` 二次校验（命中即改写为 OUT_OF_SCOPE_PRIVATE） |
| **AGT-07** | 低中 | 工具轮的 assistant 文本 delta 被静默丢弃（只进上下文不回前端）；`stream=false` 路径丢弃 `tool_call/confirmation_required`，非流式调用者拿不到确认 nonce | configurable.py:243-272（`if not tool_calls or is_last_round` 才 yield buffered）；service.py:574-595（只取 meta/done） | 第一轮未涉及 | D 新发现 | 工具轮 buffered 文本以 delta 透出（或注明"思考中"事件）；`ChatMessageData` 增加 `confirmation` 可选字段 |
| **AGT-08** | 低 | 双重实现死代码：`AgentOrchestrator.run_read_tools/_run_read_tool/_search_tool/_tool_message/_parse_tool_call`（约 120 行）无任何调用方，与 `ToolRuntime` 并行演化 | orchestrator.py:673-790；全仓 grep `run_read_tools` 仅定义处命中 | #9 阶段一"读工具并行"方案 | D 新发现 | 删除或标注 deprecated + 加残留告警，避免两套鉴权口径分叉 |
| **AGT-09** | 中低 | 中断恢复不完整：`reap_stale_personal_tasks` 将超时 `running` 置 `failed`，但不标 `needs_reconciliation`、不写执行记录 → 若崩溃发生在"业务行已提交、任务未 completed"窗口，会留下已写入业务行 + failed 任务且无可对账信号 | task_service.py:788-829；对照 executor.py:634-671（正常失败会标 needs_reconciliation） | #13 无状态机/无恢复 | B 部分修复（状态机闭环，恢复语义缺一半） | reap 时置 `needs_reconciliation=true` + 写一条 `verification_passed=NULL` 的回收记录；补"提交后崩溃"模拟测试 |
| **AGT-10** | 低 | `run_builtin_tools` 仍"命中首个即 return"，datetime 与数学同时出现时只注入一条 | service.py:213-232 | #9-2 未支持多工具连续调用 | E 设计保留（已被 ToolRuntime 取代） | 若保留该兜底，改为按优先级合并多条 `<tool_results>`；否则在文档标注"仅确定性兜底" |
| **AGT-11** | 低 | `tool_call`/`confirmation_required` 帧不落库（`Message` 无对应字段），历史会话回看无工具轨迹，只能靠 `agent_run_logs`/`personal_tasks`/`agent_execution_records` 间接拼接 | chat/schemas.py:44-53；service.py:490-493 | 第一轮未涉及 | D 新发现 | 可选：assistant 消息存 `tool_calls` 摘要（脱敏，最多 N 条），或前端按 task_id 关联任务中心 |
| **AGT-12** | 低 | 测试真实性缺口清单（伪探测用例、SSE 前三例纯 mock、`_persist_partial` 零覆盖、Sequential 探针偏差） | 见第六节 | 第一轮未涉及 | D 新发现 | 按第六节逐条补"真实编排整链"与"断连持久化"用例 |

> 说明：AGT-01/02 与 #8-1/#8-2 同源但性质不同——AGT-01 是"注入点覆盖不全"，AGT-02 是"键空间双轨导致的条件性降级"，二者需一并修复（`derive_plan` 与六 Agent 对齐可同时消解）。

---

## 八、本域结论

**Agent 能力真实实现程度：已从"关键词脚本 + 单次 LLM 调用"升级为"可运行的真实受控多 Agent 执行器"** —— Function Calling（tools 透传 / 非流式与流式 tool_calls 解析 / 最多 4 轮工具循环 / 3 次上限 / 总预算）、身份强绑定与双层授权、写→确认→执行→写后验证的真实事务闭环、六 Agent 注册驱动装配、SSE 双帧协议、个人任务状态机均为**代码级真实实现**，且由 8 个以上的强断言测试（真实 DB/事务/并行）守护；第一轮 #8-1/3/4/5、#9-1/2/3/4、#13 的核心缺口大部分已修复或明确降级为设计保留。

**一句话结论：能力是真的，但"路由键空间仍双轨（旧键 vs 六 Agent）+ SEQUENTIAL 接力只对新 Skill 生效 + 额度按 CHAT 行数放大 + 连通探测仍伪成功"这四处会让真实效果打折扣，其中 AGT-02（仅 6 Agent 种子时主链路静默降级 general）与 AGT-01（办事指南串行不接力）最需要在下一批优先收敛。**