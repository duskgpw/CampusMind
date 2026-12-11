# R3 方案内部一致性 / PRD 覆盖 / 代码契约差异审查报告

- **审查角色**：独立架构评审者（只读，未修改任何源码与既有文档）
- **审查基线**：`main@8360b6b` 工作区（现有迁移 `0001_initial_schema.py` / `0002_agent_registry_and_run_logs.py`，现有 ORM 18 表）
- **被审对象**：`V1.1_TARGET_ARCHITECTURE.md`、`V1.1_DATABASE_DESIGN.md`、`V1.1_API_DESIGN.md`、`V1.1_DEVELOPMENT_ROADMAP.md`、`V1.1_ACCEPTANCE_CRITERIA.md`、`V1.1_RISK_ASSESSMENT.md`、`CampusMind V1.1 产品需求规格说明书（PRD）.md`
- **代码事实核对对象**：`backend/app/core/database.py`、`backend/app/main.py`、`backend/app/common/{schemas,exceptions}.py`、`backend/app/modules/{tickets,knowledge,users,quotas,chat}/`、`backend/app/worker.py`、`frontend/src/api/sse.ts`、`frontend/src/hooks/useSSEChat.ts`、`scripts/eval_32_questions.py`

> 行号口径：`文件:行` 均为审查时文件实际行号。D=数据库设计，A=API 设计，T=目标架构，R=路线图，AC=验收标准，RK=风险评估。

---

## 一、已核验一致项（无冲突，供复核对照）

| # | 核验项 | 结论 | 证据 |
|---|---|---|---|
| 1 | Alembic 迁移编号 | **不冲突**：仓库现有 `0001`/`0002`，方案新增 `0003`/`0004` 编号连续、`down_revision` 链可衔接 | `backend/alembic/versions/0002_*.py:16-17` |
| 2 | 现有表数量基线 | **一致**：现有确为 18 张表（`__tablename__` 实点 18 个） | `backend/app/modules/*/models.py` |
| 3 | Envelope / PageData 沿用 | **一致**：`code/message/data/request_id`、`items/total/page/page_size` 与 A:3 声明相符 | `backend/app/common/schemas.py:11-20` |
| 4 | 池中 5 类 SSE 帧 | **一致**：`meta/citations/delta/done/error`，A:99 沿用表述准确 | `backend/app/modules/chat/service.py:446-497` |
| 5 | LLMGateway 复用点 | **一致**：`chat_completion` / `chat_completion_stream` / `create_embeddings` 均存在 | `backend/app/modules/ai_gateway/gateway.py:100,159,176` |
| 6 | QuotaService 动态校验点 | **一致**：`get_role_policy(role)` 已返回含 `max_input_chars` 的 dict | `backend/app/modules/quotas/service.py:100-148` |
| 7 | `get_client_ip` 改造点 | **存在**，且 `knowledge/admin_router.py:44`、`ai_gateway/admin_router.py:22` 仍在用 `request.client.host`，与 R:33 描述吻合 | `backend/app/common/deps.py:28-38` |
| 8 | 个人文档解析器复用 | **一致**：现有 `extract_pages` 仅支持 pdf/docx/txt/md，含扫描件防呆，A:47 上限 20MB 与 `MAX_UPLOAD_MB=20` 一致 | `knowledge/parsers.py:78-88`、`core/config.py:39-40` |
| 9 | 6 大 Agent 与 PRD 9.1 | **一致**：命名/职责与 PRD 第九章建议清单一一对应 | PRD:869-879 |
| 10 | `OUT_OF_SCOPE_PRIVATE` 现状 | **核实吻合**：现有特征词硬拦截客观存在，T:136 的重塑描述属实 | `chat/intent_router.py:49,116`、`prompts.py:70` |
| 11 | `agent_run_logs.message_id` 现状 | **核实吻合**：orchestrator 落库仍写 `message_id=None`，D:29 "修复回填"属实 | `agents/orchestrator.py:730` |
| 12 | 现有 `BAD_REQUEST`/`FILE_TOO_LARGE`/`INTERNAL_ERROR` | 存在，A:9 的"现有错误码清单"将其遗漏（见 R3-12） | `common/exceptions.py`、`main.py:120` |

---

## 二、问题清单

| 编号 | 位置（文件:章节/行） | 问题描述 | 类型 | 严重度 | 建议修正 |
|---|---|---|---|---|---|
| R3-01 | D:4（迁移方式）+ D:52（`personal_profiles.class_id` FK `sim_classes`）+ D:215（`sim_classes` 定义在 0004） | **跨迁移前向外键**：`0003_v11_personal_and_agents` 建 `personal_profiles` 时引用 `sim_classes(id)`，但该表由 `0004_v11_campus_sim_business` 才创建 → `alembic upgrade head` 到 0003 必失败；反之 `downgrade 0002` 也需先降 0004。方案未定义两阶段加 FK 策略，P0-02 "36 表建表 + 往返无报错"不可达 | 内部矛盾 | 阻断 | 三选一并写入 D §迁移：①把 `sim_classes/sim_courses` 等基础教务表前移至 0003；②`personal_profiles.class_id` 先只建普通列、在 0004 内 `create_foreign_key`；③取消该 FK、改为应用层校验。同步在 R:45 写明 `upgrade→downgrade 0003→upgrade` 的依赖顺序 |
| R3-02 | A:18（`VERIFICATION_FAILED` "事务回滚"）+ R:94（"同事务后回查验证"）+ RK:17（写后回查） vs `tickets/service.py:218,262,308`、`knowledge/service.py:98,127,144`、`core/database.py:29-32` | **确认执行的事务边界不存在**：现有 Service 层统一自行 `commit()`，`get_db` 仅 `yield` 不控事务；而方案要求"状态置 running → 写业务表 → 回查 → 置 completed → 写审计"原子完成，并承诺验证失败回滚。现状下业务行已被工具层提交，`VERIFICATION_FAILED` 无法回滚，BLK-03/BLK-05 的"真实状态"举证会被污染 | 契约冲突 | 阻断 | 明确事务契约：Tool Service 一律不提交（`commit=False` 或返回 unit-of-work），由 `ToolExecutor` 统一 `commit/rollback`；或定义"预写 + 对账补偿"方案并在 A:18 给出可核验的失败样例（DB 行数为 0） |
| R3-03 | A:93（`publish_immediately=true` "需携带已确认 task_id 或显式确认标记"）vs RK:15（"绝不在对话流中直接写业务库"）、AC:12（BLK-02） | **确认门控存在旁路**：教师通知接口允许"显式确认标记"即可发布，等价于绕过已确认 `personal_task_id` 校验；与"无确认不得发布"的红线直接冲突，且无法机械判定什么是"显式确认标记" | 内部矛盾 | 阻断 | 删除"或显式确认标记"分支，统一为"仅接受 `status='completed'` 或 `awaiting_confirmation→confirm` 状态机的 task_id"；`publish_immediately` 只作为 `confirm` 内的执行选项，不落在公开 API |
| R3-04 | A:79-82（`POST /student/repair-orders` 直建单）+ D:222（`business_repair_orders.idempotency_key` 仅字段无唯一索引）+ RK:16（声称三层部分唯一索引） | **直接 REST 入口无幂等兜底**：学生可直接 POST 报修获取 `RP-YYYYMMDD-NNNN`，但该表 `idempotency_key` 无唯一约束（DB 只给 `personal_tasks` 建了部分唯一索引），双击/重试即重复建单，违背 RK 风险 6 与 BLK-02 | 内部矛盾 | 阻断 | 在 0004 为 `business_repair_orders(tenant_id, idempotency_key)`、`business_notifications(tenant_id, idempotency_key)` 建部分唯一索引；或明确"报修/通知只允许经 `/personal/tasks/{id}/confirm` 落库"，删除直连写端点 |
| R3-05 | A:92（`GET /teacher/notifications`）+ A:22-134（无学生侧通知接口）+ D:223（`business_notifications` 无已读/收件视图）+ AC:34（T-12 "查看发布记录与**学生通知视图**"） | **验收用例 T-12 不可执行**：方案没有任何"学生读取本人班级通知/作业提醒"的端点，`business_notifications` 也未定义收件/已读状态，而 T-12 与 PRD 8.3、§15 均要求学生侧可见；DB §1.2 反而以"无未读/已读状态"作为不复用 `notices` 的理由，自相矛盾 | PRD 遗漏 | 阻断 | 补 `GET /api/v1/personal/notifications`（按 `recipient_user_ids` 过滤）+ `POST /{id}/read`；`business_notifications` 增 `read_at`/收件明细表；在 T-12 增加学生侧重读断言 |
| R3-06 | D:33（"共 16 张新表"）vs D:209（"8 表"）vs D:213-224（3.27~3.36 实为 10 张）vs D:226（"共 18 张新表…36 张表"）vs R:13,39（18 张/36 张） | **表数量四处自相矛盾**（16/8/10/18），导致验收"36 张表完整建表"、P0-02 建表范围无法机械核验 | 内部矛盾 | 高 | 统一为 18 张（Personal 7 + 执行记录 1 + 校园业务 10），修正 D:33 与 D:209 标题；在 R:39 列出 18 张表名清单作为核验依据 |
| R3-07 | R:12-19（阶段 0~5 估算表） | **P0 工作量合计不自洽**：明细下界 2+5+4+3+4+2=**20 人日**、上界 26，而表中"P0 合计 16–20 人日"；下界 16 在任何组合下都不成立。另阶段 3 单任务（3–4 人日）承载 `campus_sim` 全域 + 种子 + 2 个完整闭环，P1 3–4 人日承载 4 个闭环，与阶段 2（4–5 人日做 ToolRuntime + 6 Agent）明显失衡 | 内部矛盾 | 高 | 重算：P0 ≈ 20–25 人日、P0+P1 ≈ 28–33 人日（或压缩范围）；为 P0-05~P0-07 逐任务补人日，使合计可加总复核 |
| R3-08 | A:99（新增帧"可安全忽略…符合 `sse.ts` 的 `default: break` 设计"）+ R:114（P0-08 文件清单未含 `sse.ts`） vs `frontend/src/api/sse.ts:107-126` | **SSE 扩展帧的落点自相矛盾**：`sse.ts` 的 `switch` 只有 5 个 case + `default: break`，未知事件被**丢弃**，不可能到达 `useSSEChat`；方案却把"丢弃"当成"向后兼容"的证明。且 P0-08 未把 `frontend/src/api/sse.ts` 列入改造文件，按文档实施时前端收不到 `tool_call`/`confirmation_required` | 契约冲突 | 高 | 在 `SSEHandlers` 增 `onToolCall`/`onConfirmation` 并补 `sse.ts` 的 case（或增加 `onUnknown` 透传）；把 `frontend/src/api/sse.ts` 写入 P0-08 涉及文件；A:99 改为"未知帧由前端显式透传/忽略，需同步升级 sse.ts" |
| R3-09 | A:59（`confirm` 支持 `overrides`）+ R:94 / RK:14（身份参数覆写原则） | **`overrides` 未定义白名单与幂等语义**：微调参数可覆盖 `pending_action_payload`，若允许 `user_id/student_id/teacher_id/target_class_id` 或改变 canonical payload，则既突破"身份参数字段从 Schema 中剔除"的注入防线，也使 `idempotency_key` 与实际写入不一致（重复建单） | 契约冲突 | 高 | 按 `action_type` 定义 overrides 的 Pydantic 白名单（禁身份/归属字段）；overrides 生效后重算 canonical hash 并原子替换幂等键，或明确"overrides 不变更幂等主体" |
| R3-10 | D:118-133（`personal_knowledge_chunks`）+ A:49（`reindex` 重投）+ R:73 | **重复切片无约束**：`(document_id, chunk_index)` 只是普通索引，`reindex` 或 ARQ 重试会追加新切片（旧切片不删或删失败）→ 重复向量、检索重复命中、token 成本翻倍；同时 `personal_documents` 无 `(owner_id, file_hash_sha256)` 唯一约束，同文件可重复入库 | 契约冲突 | 高 | 建 `uq_personal_chunks_doc_idx (document_id, chunk_index)` 与 `uq_personal_docs_owner_hash (owner_id, file_hash_sha256)`；`reindex` 定义为"先删后建 + 同事务"；补 ARQ 重试幂等测试 |
| R3-11 | R:70（`UnifiedKnowledgeRetriever` "支持按需单域或联合检索"）+ `knowledge/retriever.py:38-90`（`RETRIEVAL_TOP_K`/`RETRIEVAL_MIN_SCORE`，SQL 先 `LIMIT` 再阈值过滤） | **联合检索排序规则缺失**（风险遗漏）：未定义两域各自 top_k、合并后排序/去重/总条数上限、`min_score` 是否同阈值、公共检索现有"先 LIMIT 后断阈"行为在合并后是否会造成某域被饿死；亦未定义 HNSW 在 `owner_id` 过滤下的召回不足（需 `hnsw.ef_search`/iterative scan） | 风险遗漏 | 高 | 在 D/A 增"联合检索算法"小节：各域 top_k（如 5/3）、按 similarity 归并、`hash(document_id+chunk_index)` 去重、总条数上限、每域阈值配置项；补 `hnsw.ef_search` 参数与召回评估用例（T-05 增加断言） |
| R3-12 | A:9（现有错误码清单）vs `common/exceptions.py`、`main.py:95-124` | **错误码清单与代码不一致**：遗漏 `BAD_REQUEST`、`FILE_TOO_LARGE`（413，上传超 20MB 必触发）、`INTERNAL_ERROR`；新增 `VERIFICATION_FAILED=500` 与全局 `INTERNAL_ERROR` 语义重叠；上传超限场景在 A:47 未给错误码 | 内部矛盾 | 中 | 补全现有清单并标注"上传超限→413 FILE_TOO_LARGE"；`VERIFICATION_FAILED` 定 409/422 或复用 500 且写明与 `INTERNAL_ERROR` 的区分 |
| R3-13 | A:24（"跨用户一律 404"）vs T:159（"非本人授课班级返回 403"）vs RK:11（"不匹配一律 NotFoundError(404)"）vs AC:11（BLK-01 "403 或 404"）、AC:32（T-10 直调 API 403） | **越权状态码策略三处不一致**：同一"资源不属当前用户"场景，文档分别要求 404、403、二选一，导致 BLK-01 无法机械判定，也易让实现与验收互相扯皮 | 内部矛盾 | 中 | 统一规则并写成表格：①按主键取资源但非本人 → 404（不泄露存在性）；②角色不匹配（`require_roles`）→ 403；③准入后业务归属校验失败（教师查他人班级）→ 403。同步修订 BLK-01 判定口径 |
| R3-14 | T:170（`cli.py` 扩充 `init-demo`）vs D:230、R:105（`cli.py seed-v11-demo`）vs A:132（`/admin/demo-env/reset`） | **种子命令名三处不一致**，且 `reset` 与 `seed` 是同一重建逻辑还是两套实现未说明（重复实现/演示数据漂移风险） | 内部矛盾 | 中 | 统一为 `seed-v11-demo`（幂等 upsert）；`/admin/demo-env/reset` 内部复用同一 `seed_v11_demo(force=True)` 服务函数；R:105 与 T:170 同步修订 |
| R3-15 | T:143（"严格遵循 PRD 第十章 **9 步**标准化闭环"）vs PRD:981-1007（第十章实为 **12 步**，且"校验权限"在第 3 步） | **PRD 引用错误**：TARGET 自拟 9 步并声称是 PRD 第十章原文，步骤数与"权限校验/用户确认"次序均与 PRD 不同；后续 8 个业务表都按这套错位步骤举证 | 内部矛盾 | 中 | 改为"对 PRD 第十章 12 步的归并实现（映射表：PRD 步骤 1~12 → 业务链路 9 环节）"，或直接按 12 步重写第四章表格 |
| R3-16 | R:27（P0-01 涉及文件）+ T:171（"调整 `OUT_OF_SCOPE_PRIVATE` 与个人业务路由边界"）vs `chat/skills/__init__.py:54-84`、`chat/intent_router.py:49-116` | **实施落点遗漏**：重塑 `OUT_OF_SCOPE_PRIVATE` 必须改 `intent_router.py`（特征词/路由）与 `chat/skills/__init__.py`（`_SKILL_BY_AGENT_KEY` 注册），两者均未出现在 P0-01 文件清单（P0-06 只列 `intent_router.py`） | 契约冲突 | 中 | 把 `backend/app/modules/chat/skills/__init__.py`、`prompts.py` 补入 P0-01/P0-06 涉及文件，并注明 5 个旧 Agent 与 6 个新 Agent 共存的注册与白名单迁移策略（T:83 的"或"需决策） |
| R3-17 | A:29-33（`/personal/profile`）vs `users/router.py:25-37`（`GET/PATCH /users/me`）、`frontend/src/App.tsx:125`（`/app/profile`） | **个人档案双写入口未收敛**：现有 `/users/me` 可改 `display_name` 等，V1.1 又开 `/personal/profile` 管 `full_name/phone_mock/bio`，未定义字段归属、谁是唯一真源、两处并发修改如何一致；前端 `/app/profile` 与新增 `/app/personal/*` 亦重叠 | 契约冲突 | 中 | 明确"身份字段→users，扩展档案→personal_profiles"的字段映射表与只读/可写矩阵；前端合并 `/app/profile` 或声明其为"账户设置"、与新页互不重复 |
| R3-18 | RK:15（"绝不在对话流中直接写业务库，仅生成 awaiting_confirmation 预览单"）+ AC:12（BLK-02 "对应业务表记录数 0 增长"）vs D:223（通知"未经确认处于 DRAFT"）+ D:145（`personal_tasks` 预写 `awaiting_confirmation`） | **"0 增长"口径与 DRAFT 设计冲突**：DB 允许未确认通知以 `DRAFT` 落 `business_notifications`、允许 `personal_tasks` 预写草案，而 BLK-02 按"业务表 0 增长"判定即被违反，与 T-12"确认前不存在 PUBLISHED"的口径也不一致 | 内部矛盾 | 中 | BLK-02 改为"业务**终态**记录 0 增长（`PUBLISHED`/`SUBMITTED`/日程 ACTIVE）+ `personal_tasks` 仅允许 1 条 awaiting_confirmation 草案"；D:223 删除 DRAFT 落库（草案只存 `pending_action_payload`） |
| R3-19 | AC:29（T-07 "`agent_run_logs` 准确记录路由命中 knowledge_agent / student_agent / teacher_agent / task_planning / personal_assistant"）+ `agent_models.py:84-97` | **验收断言与实际字段结构不匹配**：`agent_run_logs` 只有 `route_decision`（单值）与 `agents_involved`（JSONB 数组），5 个"命中值"与 5 个测试场景并非一一对应（"个人学习计划"实为多 Agent 协作，与 T-08 重叠；`personal_assistant` 无对应场景） | 不可度量 | 中 | T-07 改为表格：场景 → 期望 `route_decision` + `agents_involved ⊇ [...]`；补一条"个人综合意图（问候+我的偏好）→ `personal_assistant`"用例 |
| R3-20 | AC:14（BLK-04 "32 题通过率 ≥90%"）+ `scripts/eval_32_questions.py:450-487` | **32 题判定含人工项**：脚本 judge 结果存在"待人工判定"分类，通过率并非全自动可复现；BLK-04 又叠加"无截断、无引用错位、无 XML 泄露"三项断言，脚本未逐项显式输出，红线不可机械核验 | 不可度量 | 中 | BLK-04 拆成可自动断言项（`passed/total`、XML 标签泄漏正则、引用与文档 ID 匹配、`finish_reason!=length`），并固定基线 JSON 快照（`evidence/v1.1/eval32_baseline.json`）；人工判定项单列并给判定人 |
| R3-21 | AC:35（T-13 第 3 项"上传纯图片扫描件→`FAILED`"） | **扫描件阈值未量化**：现有 `parsers.py` 有扫描件防呆，但方案未引用其判定口径（无文本层字符数阈值），验收无法写出确定性断言（"纯图片"边界模糊） | 不可度量 | 中 | 在方案写明复用 `parsers.py` 判定函数名与阈值，T-13 断言改为"`processing_status='FAILED'` 且 `error_message` 含扫描件关键字" |
| R3-22 | R:73（"每人 50 份或 200MB 软上限"）+ A:47（仅单文件 20MB） | **配额风险对策无落点**：DB 无配额字段、API 无配额查询/拒绝错误码、Service 无计数逻辑，磁盘耗尽风险实际未缓解 | 风险遗漏 | 中 | 在 D 增 `personal_quota`（或复用 policy）字段与 `QUOTA_EXCEEDED` 触发点；A:47 增配额预检描述；R:73 标为"阶段 1 必做"而非"潜在" |
| R3-23 | RK:27（非安全风险仅 3 项）+ R:122（SSE 确认后同步"需注意"） | **风险遗漏 4 类**：①迁移回滚（0004 downgrade 顺序、HNSW 索引 drop 耗时、36 表回退后数据不可恢复）；②文件存储清理（DB 删除成功/磁盘删除失败、ARQ 失败残留孤儿文件）；③SSE 确认中断恢复（`done` 后确认结果如何回写会话、刷新后确认卡状态丢失）；④ARQ 重复处理（见 R3-10） | 风险遗漏 | 高 | RK 增 4 条并给工程对策：迁移回滚脚本与演练、`storage_path` 清理任务 + 孤儿扫描定时器、确认结果以新 assistant 消息落库（定义 `role='assistant', source='tool_result'` 约定）、ARQ 幂等键 |
| R3-24 | PRD:1191（13.2 "任务执行支持状态恢复"）+ A:52-64（任务接口） | **PRD 稳定性要求无落点**：方案只有"确认挂起/恢复"，未定义 `running` 超时回收、进程重启后 `awaiting_confirmation`/`running` 任务的对账与恢复、`agent_execution_records` 中断补偿；也无定时回收任务 | PRD 遗漏 | 高 | 增"任务恢复"小节：`running` 超时（如 5min）→ `failed` + 原因；启动时扫描 `running` 孤儿任务；ARQ 定时任务 `reap_stale_personal_tasks`；A 增管理端/运维对账端点或命令 |
| R3-25 | D:219（`sim_grades.has_disciplinary_penalty`）、D:217（`sim_course_enrollments uq(student_id, course_id)`）、D:215-224（`is_mock_data` 未覆盖 3.29/3.33） | **模拟域建模缺陷**：处分是学生级属性却按课程行重复存（GPA/处分不一致直接影响奖学金核查 T/P1-02）；选课唯一键缺 `semester`，跨学期重修冲突；`sim_course_enrollments`/`business_assignment_submissions` 未标 `is_mock_data`，与"所有模拟业务表均含 `is_mock_data`"的脚注不符 | 内部矛盾 | 中 | 处分移至 `personal_profiles` 或 `sim_students`；唯一键改 `(student_id, course_id, semester)`；补齐两张表 `is_mock_data` |
| R3-26 | D:52（`class_id` FK）与 D:222-223（`business_*.task_id` FK `personal_tasks`） | **模块双向依赖**：Personal 域依赖 CampusSim（`sim_classes`），CampusSim 域又依赖 Personal（`personal_tasks`），与 T:3 "最小改造/清晰边界"原则冲突，且会让模块迁移、Mock 与测试夹具互相牵连 | 内部矛盾 | 中 | 把 `sim_*` 基础教务表定义为 campus_sim 独立根基（不含 personal FK），业务表对 `personal_tasks` 的关联改为可空弱关联或由 Personal 侧反向记录；迁移上 0003=基础（含 sim 基础表），0004=业务表（依赖两者） |
| R3-27 | A:64（`GET /personal/execution-records`）+ A:55-58（tasks 分页） | **接口契约不完整**：`execution-records` 未声明分页（`PageData`）与过滤参数，与"100% 沿用 PageData"表述不符；`GET /personal/tasks/{id}` 返回 `agent_execution_records` 轨迹但未限定条数/截断，存在长日志直出风险 | 不可度量 | 低 | 补分页参数与 `PageData` 响应；轨迹限定最近 N 步并支持分页 |
| R3-28 | R:17（"原 46 项/137 pytest/32 题回归"）vs `evidence/08-testing-reports/*`、`backend/tests/`（12 文件 128 个 `def test_*`） | **回归基线口径不明**：46 项无清单/脚本出处，137 为历史运行数（128 函数 + 参数化），未固定快照文件；基线随代码演进漂移后"137 passed"红线会失真 | 不可度量 | 低 | 归档 `evidence/v1.1/pytest_baseline.txt`（节点 ID 清单 + 结果）与 46 项验收清单引用；红线表述改为"基线节点全绿 + 新增用例全绿" |
| R3-29 | D:35（"所有新表统一时间列 TIMESTAMPTZ"）vs D:215-224（`sim_*` 无 `created_at`；`business_repair_orders`/`business_notifications` 无 `updated_at`）+ D:110（`processing_status` 小写）vs D:172,222 大写 | **命名与规范不一致**：时间列规范覆盖不全；状态枚举大小写风格混用（`pending` vs `ACTIVE`/`SUBMITTED`），与 PRD:1141 "统一任务状态"要求相悖 | 内部矛盾 | 低 | 全表补 `created_at/updated_at`；状态枚举统一小写或统一大写并集中定义常量 |
| R3-30 | D:129（`metadata` 列）+ `knowledge/models.py:106`（属性名 `meta`） | **列名与 Declarative 冲突**：`metadata` 为 `DeclarativeBase` 保留属性，不能直接作为 mapped attribute（现有 `knowledge_chunks` 已用 `meta` 别名规避），文档未注明，直接照抄会 `TypeError` | 契约冲突 | 低 | 写明 `meta: Mapped[dict] = mapped_column("metadata", JSONB, ...)` 映射方式 |
| R3-31 | D:131（`Vector(1024)` 硬编码）vs `core/config.py:33`（`EMBEDDING_DIM: int = 1024`）+ R:48（风险已提须引用 settings） | **维度硬编码**：正文写死 1024，若 `.env` 不同则建表/写入失败；风险条目已意识到但设计正文未落实 | 内部矛盾 | 低 | 正文与迁移统一写 `Vector(settings.EMBEDDING_DIM)`，并在 P0-02 验收加"维度一致性核验"断言 |
| R3-32 | R:12（阶段 0 "基线修复与架构解耦"）vs PRD:1359（阶段 0 "现有项目审计与基线冻结"） | **阶段 0 定义偏移**：PRD 的阶段 0 是"审计+冻结"（已完成），方案把 4 项代码改造塞进阶段 0，阶段编号与 PRD 第十六章不再对应，AC:3 又按阶段引用 | 内部矛盾 | 低 | 增加"阶段 0.5 基线修复"或在阶段 1 内编号，并保留 PRD 阶段 0 的审计冻结结论（PROJECT_AUDIT 已产出） |
| R3-33 | PRD:1269-1283（P2 6 项）vs R:166-184（P2 仅 2 任务） | **P2 覆盖缺口**："更高自主性的任务执行""更完整的企业级私有化部署能力"无任务落点（P2 不阻塞，但需声明取舍） | PRD 遗漏 | 低 | 在 R §四 增一行"P2 暂不覆盖项及理由"，或按 PRD 补两条 P2 任务骨架 |
| R3-34 | `main.py:1-6`（"全部业务模块 router 的 include 由 T11 独占完成，其余任务严禁修改本文件"）vs R:52（P0-03 "注册路由至 main.py"） | **装配约定冲突**：方案要求新增 personal/student/teacher 路由并改 main.py，但项目装配点由单一任务独占的既有约定未在方案中修订，落地时会出现多人改同一文件的流程冲突 | 契约冲突 | 中 | 在方案中新增"V1.1 路由装配补丁"：按 C-ROUTER-WIRING@1 顺序追加（`tenant_router` 首位不变），并指定唯一装配责任人 |
| R3-35 | RK:27（"读工具本地 SQL <20ms 并支持单轮并行 asyncio.gather"）vs `intent_router.py:142-144`（现有 `SEQUENTIAL`）、`orchestrator.py:48-50`（`TASK_TIMEOUT_SECONDS=30`） | **缓解策略与既有编排矛盾**：现有意图路由默认 `SEQUENTIAL` 串行，RISK 的"并行读工具"在编排层无对应改造任务；30s→45s 放宽也未落成可配置项（`settings`） | 内部矛盾 | 低 | 在 P0-06 增"读工具并行 + 总超时可配置（`V11_TASK_TIMEOUT_SECONDS`）"实施项，并给出 SEQUENTIAL 链路耗时预算表 |

---

## 三、统计

| 严重度 | 数量 | 编号 |
|---|---|---|
| 阻断 | **5** | R3-01、R3-02、R3-03、R3-04、R3-05 |
| 高 | **8** | R3-06、R3-07、R3-08、R3-09、R3-10、R3-11、R3-23、R3-24 |
| 中 | **14** | R3-12、R3-13、R3-14、R3-15、R3-16、R3-17、R3-18、R3-19、R3-20、R3-21、R3-22、R3-25、R3-26、R3-34 |
| 低 | **8** | R3-27、R3-28、R3-29、R3-30、R3-31、R3-32、R3-33、R3-35 |
| **合计** | **35** | R3-01 ~ R3-35（无跳号） |

类型分布：内部矛盾 16（01、03、04、06、07、12、13、14、15、18、25、26、29、31、32、35）· 契约冲突 8（02、08、09、10、16、17、30、34）· PRD 遗漏 3（05、24、33）· 风险遗漏 3（11、22、23）· 不可度量 5（19、20、21、27、28）。

---

## 四、结论（是否可直接进入阶段 0）

**结论：不可直接进入阶段 0，需先完成 5 项阻断修订。**

方案骨架可信：Envelope/PageData、5 类 SSE、`LLMGateway`/`QuotaService`/`get_client_ip`/`parsers` 复用点均真实存在；迁移编号 `0003/0004` 与仓库 `0001/0002` 无冲突；现有 18 表与 6 Agent 职责同 PRD 第九章一致。

但 5 项阻断必须先修：①`0003` 引 `0004` 的 `sim_classes` 外键，升级必失败；②确认执行缺少事务契约（现有 Service 自 commit，`VERIFICATION_FAILED` 无法回滚）；③`publish_immediately` 可绕过确认门控，威胁 BLK-02；④报修/通知直连入口缺幂等唯一索引，重复建单；⑤T-12 要求"学生通知视图"但无接口与收件状态，验收不可执行。

同步建议：统一表数量（18）、重算 P0 工作量（≈20–25 人日）、补 `sse.ts` 落点、统一 403/404 口径、补齐任务恢复/迁移回滚/文件清理/联合检索排序四类风险。上述修订均属文档级，不涉及推翻架构；完成阻断项后可按阶段 0 启动，高/中项随阶段 1–2 并行收敛。