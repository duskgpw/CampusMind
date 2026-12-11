# R2 契约未闭合项与数据库事实核验（只读审计）

- 审计角色：独立契约/DB 审计员（只读，未修改任何源码、迁移、配置与既有文档）
- 审计基线：当前工作区 `main`（HEAD 8360b6b）
- 事实来源：仅以代码与迁移文件为准；文档主张取自 `docs/v1.1-planning/DATABASE_AUDIT.md` 及其引用的 `PROJECT_AUDIT.md` / `CURRENT_ARCHITECTURE.md` / `CURRENT_AGENT_ANALYSIS.md` / `V1.1_RISK_ASSESSMENT.md`
- 核验方式：`git grep` 精确符号检索 + 逐文件读取（未运行数据库、未执行迁移）

---

## 一、逐条核验

| 编号 | 文档断言（文件:行） | 代码事实（文件:行） | 判定 | 对结论B的影响 | 建议修正 |
|---|---|---|---|---|---|
| T2-01 | 现有 18 张表：`DATABASE_AUDIT.md:8`、`:12-29` | `app/models/__init__.py:3,7-21` 共 18 个模型类；迁移 0001 建 16 表（`0001_initial_schema.py:31,48,68,89,105,123,137,167,185,207,225,247,273,299,315,342`）+ 0002 建 2 表（`0002_agent_registry_and_run_logs.py:24,47`）=18；`0002` 文件头亦标注 "18 tables total"（`:1`） | 一致 | 支持（表清单基线成立） | 无需修正 |
| T2-02 | 「全部 18 张表均内置了 `tenant_id` 列及外键约束」：`DATABASE_AUDIT.md:55` | 16/18 含 `tenant_id`；例外：`tenants` 为租户根表无 `tenant_id`（`tenants/models.py:14-36`，`0001:31-46`）；`messages` 无 `tenant_id`（`chat/models.py:40-60`，`0001:105-122`），仅经 `conversation_id` 级联到 `conversations.tenant_id` | 部分不符 | 削弱「多租户结构良好」的绝对表述；`messages` 缺直接租户列属真实隔离弱点（跨租户越权只能靠会话关联校验），需在 V1.1 新表设计中显式带 `tenant_id` | 改为「除 `tenants`（根表）与 `messages`（仅经 `conversation_id` 间接归属）外，其余 16 张业务表均含 `tenant_id`」 |
| T2-03 | `knowledge_documents` / `knowledge_chunks` 不存在 `owner_id` 或归属作用域字段：`DATABASE_AUDIT.md:18-19,38` | `knowledge/models.py:44-83` 仅有 `tenant_id`、`uploaded_by`（`:76`，管理员操作人，无私有语义）；`knowledge/models.py:86-114` 仅 `tenant_id`/`document_id`；检索无 owner 过滤（`DATABASE_AUDIT.md:38` 描述成立） | 一致 | 支持（个人知识空间缺失成立） | 无需修正 |
| T2-04 | `max_input_chars` 已建列但未接入请求校验：`DATABASE_AUDIT.md:25`、`PROJECT_AUDIT.md:84`、`CURRENT_ARCHITECTURE.md:139` | 表/ORM 有列（`quotas/models.py:25-27`，`0001:307`）；`QuotaService.get_role_policy` 存在且返回含 `max_input_chars`（`quotas/service.py:100-102,144-151`），但全仓无任何调用方（`git grep get_role_policy` 仅命中定义处）；对话校验改为 Pydantic 硬编码 2000（`chat/schemas.py:59`） | 一致 | 支持（契约未闭合属实，属阶段 0 可直接修复项） | 建议补注：`get_role_policy` 为「已实现零调用」的死方法，而非完全缺失 |
| T2-05 | `get_client_ip` 在 `ai_gateway`/`knowledge` 两处 admin_router 未复用：`PROJECT_AUDIT.md:81,91`、`CURRENT_ARCHITECTURE.md:139` | 共享函数在 `common/deps.py:28-38`（支持 XFF/X-Real-IP）；该两处均自定义本地 `_client_ip` 直接取 `request.client.host`：`knowledge/admin_router.py:43-44`、`ai_gateway/admin_router.py:21-22`；而 `auth/router.py:29-30`、`users/admin_router.py:36-37`、`notices/router.py:69,91,108`、`guides/admin_router.py:67,82,96,131,146,160`、`tickets/{router,admin_router}.py` 已使用共享函数 | 一致（限定范围准确） | 支持（反代下审计 IP 记成内网地址的风险真实存在）；但需区分「两处未使用」≠「全仓未使用」，避免被误读为整个 IP 采集失效 | 表述精确化为「仅 `knowledge`/`ai_gateway` 两处 admin_router 未复用，其余 5 个模块已复用」 |
| T2-06 | `agent_run_logs.message_id` 恒写 `None`：`DATABASE_AUDIT.md:29,62`、`PROJECT_AUDIT.md:91`、`CURRENT_AGENT_ANALYSIS.md:48` | 唯一写入点为 `chat/agents/orchestrator.py:726-730`，字段显式 `message_id=None`；写入在独立短事务日志会话中，助手消息 ID 在 `chat/service.py:432`（`done` 帧）才产生，无法回填；ORM 列可空（`agent_models.py:71-73`），迁移可空（`0002:53`） | 一致 | 支持 | 无需修正 |
| T2-07 | `GET /admin/ai-usage/stats` 未实现，仅 `/logs`：`PROJECT_AUDIT.md:88` | `quotas/usage_router.py:4` 明确注释"本轮不实现"；仅注册 `/logs`（`:20,23`）；`main.py:185` 仅挂载 `admin_usage_router`；全仓无 `ai-usage/stats` 路由实现（`git grep` 仅命中该注释与规划文档） | 一致 | 支持 | 无需修正 |
| T2-08 | `role_applications` 建表未使用：`DATABASE_AUDIT.md:14`、`PROJECT_AUDIT.md:78,80` | 迁移建表（`0001:68-86`）与 ORM（`users/models.py:44-70`）齐全；代码引用仅 `models/__init__.py:21,27` 的注册导出，`frontend` 无任何引用；无 router/service/CLI/前端页面 | 一致 | 支持（教师申请工作流属新增功能而非复用） | 无需修正 |
| T2-09 | 「真实环境备用模型实际为同源 DeepSeek 端点模拟故障注入」：`PROJECT_AUDIT.md:84`、`V1.1_RISK_ASSESSMENT.md:28` | 配置层无任何模型端点定义：`core/config.py` 全文仅 `EMBEDDING_DIM` 等（`:22-42`），不含 `base_url`/备用模型项；端点来自 DB 表 `ai_model_configs`（`ai_gateway/models.py:26-37`）；`cli.py init-system` 不种子任何模型配置（`:150-248`）；仓库内模型种子为 mock 端点（`scripts/seed_e2e.py:30` `MOCK_BASE_URL`、`:92-108`）；全仓 `backend/app` 无 deepseek/qwen 端点常量 | 待验证 | 配置层无法证实「同源 DeepSeek」；证据文档实际结论是「百炼 chat 403/429、主备容灾未验证、实验后恢复 qwen-plus」（`evidence/08-testing-reports/阶段7_AI评测报告_32题.md:76-85`），不等于「备用=同源 DeepSeek 模拟端点」。该断言超出可追溯证据 | 改为「备用模型真实异构容灾未验证（百炼 chat 403/429）；端点由管理端 DB 录入，仓库配置层无定义，需以运行时 DB/环境取证」 |
| T2-10 | 迁移文件名/编号与「0001 = 16 表、0002 = 2 表」：`DATABASE_AUDIT.md:3` | `0001_initial_schema.py:1,12`（revision `0001`，文件头"16 core tables"）；`0002_agent_registry_and_run_logs.py:3-4,16-17`（revision `0002`，`down_revision="0001"`）；实际建表数 16+2 | 一致 | 支持 | 无需修正 |
| T2-11 | `knowledge_categories`「种子 4 类 + 入库工具扩至 7 类」：`DATABASE_AUDIT.md:17` | `cli.py:36-41 CATEGORY_SEED` 为 4 类；`scripts/ingest_campus_data.py:60-68 CATEGORY_CODES` 为 7 类；另 3 类由 `scripts/seed_categories_guides.py:33-37 EXTRA_CATEGORIES` 建库（4+3=7） | 一致（表述略含糊） | 不影响结论 | 可注明「7 类需 `seed_categories_guides` 另行建档，`init-system` 仍只种 4 类」 |
| T2-12 | `knowledge_chunks.metadata` 当前为空 `{}` 未利用：`DATABASE_AUDIT.md:19` | ORM 列 `meta` 默认 `{}`（`knowledge/models.py:107-109`）；写入处 `knowledge/tasks.py:113-121` 未赋 meta，保持默认 `{}` | 一致 | 不影响结论 | 无需修正 |
| T2-13 | `role_applications` 字段清单：`DATABASE_AUDIT.md:14` | 文档列出 `reviewer_id` 但漏列 `review_comment`、`reviewed_at`（`users/models.py:66-67`，`0001:79-80`） | 部分不符（漏报，非错误） | 不影响结论 | 补列两字段 |
| T2-14 | `messages` 经 `Conversation.user_id` 隔离：`DATABASE_AUDIT.md:37` | `Message` 仅 `conversation_id` 外键 + `ON DELETE CASCADE`（`chat/models.py:40-41`，`0001:118-121`）；会话归属在 `Conversation.user_id`（`chat/models.py:20`） | 一致 | 支持 | 无需修正 |
| T2-15 | `get_current_tenant` 固定按 `DEFAULT_TENANT_CODE` 加载默认租户：`DATABASE_AUDIT.md:56` | `common/deps.py:60-67` 按 `settings.DEFAULT_TENANT_CODE`（`config.py:24`）取租户，缺失抛错 | 一致 | 支持（应用层未放开多校） | 无需修正 |
| T2-16 | `agent_registry` 的 `duty_prompt`/`tool_whitelist`/`model_type` 运行时未消费：`DATABASE_AUDIT.md:28,61` | 三列仅存在于 ORM（`agent_models.py:29-38`）与后台 schema（`chat/agents/admin_schemas.py:15-18,26-29,49-52`）；`orchestrator.py:107,115` 的 `model_type` 为执行计划参数而非读取 registry 列，调度链无读取 `duty_prompt`/`tool_whitelist` 的代码 | 一致 | 支持 | 无需修正 |

---

## 二、文档夸大 / 漏报汇总

| 类型 | 位置 | 说明 |
|---|---|---|
| 夸大（绝对化） | `DATABASE_AUDIT.md:55` | 「全部 18 张表均内置 `tenant_id`」不成立，实为 16/18（`tenants` 根表、`messages` 例外），且 `messages` 缺租户列是实质隔离弱点而非仅措辞问题 |
| 夸大（超证据） | `PROJECT_AUDIT.md:84`、`V1.1_RISK_ASSESSMENT.md:28` | 「备用模型实际为同源 DeepSeek 端点模拟故障注入」在配置层无任何可追溯证据；现有证据只能支撑「备用（qwen-plus）403/429、异构容灾未验证」，不能支撑「同源 DeepSeek 模拟」这一具体结论 |
| 漏报 | `DATABASE_AUDIT.md:14` | `role_applications` 漏列 `review_comment`、`reviewed_at` 两个字段 |
| 漏报 | `DATABASE_AUDIT.md:8-29` | 表清单未标注 `messages` 无 `tenant_id`（表格逐字段列了 `conversation_id` 等，但未点出与第 55 行断言的自相矛盾） |
| 口径含糊 | `DATABASE_AUDIT.md:17` | 「入库工具扩至 7 类」未说明 DB 实建需额外脚本，`init-system` 仅 4 类 |
| 表述边界 | `CURRENT_ARCHITECTURE.md:139`、`PROJECT_AUDIT.md:81,91` | 「未复用 get_client_ip」限定于两处准确，但未点明其余模块已复用，存在被误读为「全仓 IP 采集失效」的风险 |

---

## 三、统计

| 判定 | 数量 | 编号 |
|---|---|---|
| 一致 | 11 | T2-01、T2-03、T2-04、T2-05、T2-06、T2-07、T2-08、T2-10、T2-11、T2-12、T2-14、T2-15、T2-16（注：T2-05/T2-11 为"限定条件下一致"，见建议列） |
| 部分不符 | 2 | T2-02（tenant_id 全覆盖）、T2-13（字段漏报） |
| 不成立 | 0 | — |
| 待验证 | 1 | T2-09（备用模型同源 DeepSeek） |
| 合计 | 16 条核验项（其中主项 9 条 + 附带核验 7 条） | — |

> 注：统计栏中"一致"含 T2-05、T2-11 两项"限定表述下成立"，若按严格字面口径，二者可计入"部分相符"，则一致 9 / 部分不符 4 / 待验证 1。

主项 9 条（任务清单第 1~9 项）结论：**成立 7 条、部分不符 1 条（tenant_id 全覆盖）、待验证 1 条（备用模型同源）**。

---

## 四、结论（约 200 字）

`DATABASE_AUDIT.md` 对表结构、18 张表清单、迁移 0001/0002 的 16+2 拆分、`role_applications` 建表未用、`knowledge_*` 无 `owner_id`、`knowledge_chunks.metadata` 未利用的判断均与代码一致；`PROJECT_AUDIT.md` 所列 `max_input_chars` 未接入、`get_client_ip` 两处未复用、`agent_run_logs.message_id` 恒 `None`、`/admin/ai-usage/stats` 未实现亦逐条可复核，结论 B（契约未闭合项属实、可作阶段 0 修复输入）总体成立。需修正两点：一是 18 张表并非全部含 `tenant_id`（`tenants`、`messages` 例外，后者是真实隔离缺口）；二是「备用模型=同源 DeepSeek 模拟端点」超出配置层证据，现有证据仅支持"备用 qwen-plus 403/429、异构容灾未验证"。其余为口径含糊与字段漏列，不影响结论方向。