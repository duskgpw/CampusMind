# T2 RAG 与知识库独立审计

**审计人**：RAG/知识库审计员（T2）｜**审计方式**：只读源码 + 既有证据交叉核对，不运行 pytest、不调用真实模型
**代码基线**：`a990364`（工作区 HEAD `328a77f`，其上仅多一份 docs 审计基线提交，代码无差异）
**第一轮基线**：`a0bed5e`；第一轮结论来源：`docs/v1.1-planning/PROJECT_AUDIT.md` 第二部分 #4/#5/#6/#10、`evidence/11-project-audit/04_AI与Agent实现情况盘点.md`（下称「04 盘点」）、`docs/v1.1-planning/review/V1.1_INDEPENDENT_REVIEW_DIFF.md`
**证据标注口径**：【代码证据】= 当前源码可复核（附 `文件:行号`）；【运行证据（历史）】= 仓库内既有评测/测试产物，注明时点与基线，不代表本轮实测；【推测】= 静态推断、未经运行验证
**交叉分类口径（本报告采用）**：A=第一轮结论成立/可复核；B=第一轮夸大或绝对化，需下调；C=第一轮漏报（本轮新增）；D=第一轮方向正确但结论不完整；E=第一轮结论证据不足，本轮补强或降级

---

## 一、入库与检索链路真实性（逐环节结论）

### 1.1 入库链路（真实实现，链路完整）

| 环节 | 结论 | 证据 |
|---|---|---|
| 上传/校验/落盘 | 真实 | `knowledge/service.py:206-277`：扩展名白名单 `pdf/docx/txt/md`（`:29,221-223`）、`MAX_UPLOAD_MB=20`（`:224-228`，`core/config.py:46`）、SHA-256（`:244`）、写 `UPLOAD_DIR`（`:232-235`）、`PENDING` 落库（`:250`）、审计（`:255`） |
| 任务投递 | 真实但**弱保证** | `service.py:270-276` ARQ 投递失败仅 `warning`，文档停留 `PENDING`，依赖人工重索引兜底（代码注释自述） |
| 异步处理状态机 | 真实 | `knowledge/tasks.py:71-147`：`PENDING→PROCESSING`（`:85`）→`READY`（`:126`）；确定性失败直接 `FAILED`（`:90-102`）；瞬时失败 `Retry(defer=2**job_try)` 最多 3 次（`:133-147`）；切片「单事务先删后插」幂等（`:108-129`） |
| 解析 | 真实，能力边界明确 | `parsers.py:50-55` PyMuPDF 按页取文本；`:58-64` DOCX 段落 + 表格逐行 `join`；`:67-75` UTF-8→GB18030 回退；`:98-103` 平均每页有效字符 < 20 判定扫描件并 `FAILED` |
| 切片 | 真实，但**跨页缺陷** | `chunker.py:12-13` 600 字/100 重叠；`:40-45,60-63` 句读/换行边界；`:27-30,83-88` 每块注入「【文档：标题｜发布单位】」上下文前缀；`:85-97` `chunk_index` 全文档连续、按页记录 `page_number` |
| Embedding | 真实 | `ai_gateway/gateway.py:200-238`：租户级 `EMBEDDING` 配置、按 `EMBEDDING_BATCH_SIZE=10`（`config.py:34`）分批、返回数量校验、失败整体抛 `AiProviderUnavailableError` 并记 FAILED 用量 |
| 向量落库 | 真实 | `tasks.py:112-123` → `knowledge/models.py:110-112` `Vector(settings.EMBEDDING_DIM)`（1024，`config.py:33`）；迁移建 HNSW 索引 `backend/alembic/versions/0001_initial_schema.py:414-415`（`vector_cosine_ops, m=16, ef_construction=64`） |
| 个人知识库入库 | 真实（复用同一解析/切片） | `personal/knowledge_tasks.py:70-187`：Redis `SETNX` 幂等（`:84-93`）、复用 `extract_pages/chunk_document`（`:110-118`）、单事务替换（`:125-142`）、`ready`（`:151`）、`finally` 释放锁（`:178-187`） |

**入库链路唯一实质缺口（RAG-07/RAG-16）**：
- 【代码证据】`chunker.py:86-97` **按页独立切片**：跨页条款被硬切断、页与页之间没有重叠（100 字重叠只在页内生效），且每页至少产生一个 chunk（短页成为碎片块）；`parsers.py:54` PDF 用 `get_text("text")`，表格结构与多栏顺序不保留；扫描件仅拦截不 OCR（`parsers.py:16,98-103`）。
- 【代码证据】公共库 `upload_document` 写入 `file_hash_sha256`（`service.py:244`）但**从不查重**（全文件无 hash 查询），重复上传会生成重复文档与重复切片（个人库有 409 查重，见 5.3）。

### 1.2 检索链路（真实实现，单路向量）

| 环节 | 结论 | 证据 |
|---|---|---|
| 查询向量 | 真实 | `orchestrator.py:941-943` 用 `intent.rewritten_query or content` 经 `gateway.create_embeddings` 生成（改写查询参与检索） |
| 强过滤 | 真实且严格 | `knowledge/retriever.py:63-71`：`tenant_id + processing_status='READY' + effective_status='ACTIVE' + expires_at 未过期`；`orchestrator.py:1110-1119` 分类检索同样过滤 |
| 相似度与阈值 | 真实 | `retriever.py:48-49,72-74` `1 - cosine_distance` 降序；`:45-46` 默认 `RETRIEVAL_TOP_K=6`、`RETRIEVAL_MIN_SCORE=0.45`（`config.py:35-36`）；`:79-82` 低于阈值 `break` |
| 分类过滤 | 真实（按 Skill 声明） | `orchestrator.py:939` 取 `skill.knowledge_categories`；`:1092-1142` 按 `KnowledgeCategory.code IN (...)`；各 Skill 声明见 `service.py:68`、`academic.py:54`、`campus_life.py:53`、`knowledge_agent.py:28`；`campus_rag` 无 `knowledge_categories` → 直接全库 |
| 分类优先 + 全库归并 | 真实 | `orchestrator.py:951-959`：分类命中 **≥2 且 top1 ≥ 0.58** 才采用分类结果，否则全库检索并与分类结果合并；`:1069-1090` 按 `chunk_id` 去重、相似度降序、非联合场景截断 `RETRIEVAL_TOP_K=6` |
| ServiceGuide 关键词兜底 | 真实但粗糙 | `orchestrator.py:960-961` 仅在「全库也无命中 且 skill_id=='service'」时触发；`:1018-1034` 用**查询字符集合与 `title+content` 的重叠字符数**内存排序（虚字「的/了/哪/么」同样计分、无长度归一化、无 TF/IDF）；`:1036-1067` 指南正文拼为伪 chunk（`similarity=0.50` 硬编码） |
| 个人知识检索 | 真实接入 | `orchestrator.py:932-935,963-976`：`user 存在` 且（`HYBRID` 或 skill ∈ `knowledge_agent/personal_assistant/campus_rag`）时调用 `PersonalRetriever`；`personal/retriever.py:93-149` 强制 `tenant_id + owner_id + deleted_at IS NULL + ready`，`PERSONAL_TOP_K=5 / min_score=0.40`（`:35-36`） |
| 公共+个人联合归并 | 真实但**重复实现** | `orchestrator.py:985-1013` 在编排层自行构造 `UnifiedChunk` 并 `_merge_chunks`（上限 8、个人先保 3，`:1077-1089`）；`personal/retriever.py:152-241` 的 `UnifiedKnowledgeRetriever` **全仓无业务调用点**（grep 仅命中定义处） |
| 检索异常 | fail-closed | `orchestrator.py:1014-1016` 捕获后 `return []`，后续走无依据路径；个人域失败仅 `warning` 并降级空列表（`:974-976`） |

**检索链路实质缺口**：
1. 【代码证据】**公共检索未设置 `hnsw.ef_search`**：个人检索显式 `SET LOCAL hnsw.ef_search = 100`（`personal/retriever.py:43-50,101`），而 `knowledge/retriever.py:38-96` 与 `orchestrator.py:1092-1142` 均无该设置 → 公共检索使用 PG 默认 `ef_search=40`（推测：HNSW 近似扫描宽度仅 40，与个人域 100 不一致，长尾条款召回可能更低）。
2. 【代码证据】**`UnifiedKnowledgeRetriever` 未接入**，G-08 的 `PUBLIC_MIN_SCORE/PUBLIC_STRONG_SCORE/is_strong/public_top_k` 语义在编排层被复刻且**未复刻强命中标记**（`personal/retriever.py:78-79,212` 的 `is_strong` 在主链路恒为 `False`）→ 无测试保护、两处口径漂移风险。
3. 【代码证据】**无 BM25/tsvector/关键词混合检索、无 Rerank、无多路查询召回、无 MMR/多样性控制**（全仓 grep 仅 `guides/notices/faq` 服务层的 `keyword` 参数，检索链未调用）；召回完全依赖单一 embedding + 阈值。
4. 【推测】HNSW + 元数据过滤（tenant/status/expiry）在 pgvector 下是「近似扫描后过滤」，过滤选择性高时实际返回可能不足 `top_k`，进一步放大「长尾条款召回不足」。

---

## 二、跨文档检索与综合总结能力判定

### 2.1 判定：**部分实现**（不是「未实现」，也达不到「完整跨文档综合总结」）

**已真实实现的部分**
- 多文档聚合注入：【代码证据】`prompts.py:89-101` `group_chunks_by_document` 按 `document_id` 首次出现顺序聚合、分配 1-based 文档序号；`:104-124` 同一文档多 chunk 以 `\n...\n` 合并为 `<doc index/title/source_url/scope>`，即「文档级去重 + 多文档同 prompt」。
- 多文档检索：一次查询可命中多个文档的 chunk（`retriever.py:50-74` 不限文档数），3 类意图具备分类过滤（见 1.2）。
- 答案级合并：【代码证据】`orchestrator.py:536-624` 多 Agent（SERVICE_GUIDE 可派生 `["academic","service"]` / `["service","campus_life"]`，`intent_router.py:325-331`）→ 子 Agent 各自检索（`:638-650`）→ `_master_merge` 单次汇总（`:792-829`），master 同时收到合并后的 `merged_chunks`（`:840`）+ 子答案（`:851-857`），并有「禁止沿用子 Agent 旧编号」约束（`:182`）。

**未实现 / 名存实亡的部分**
- 【代码证据】**文档级配额缺失**：检索与归并只做 `chunk_id` 去重（`orchestrator.py:1071-1076`），没有「每文档最多 N 个 chunk」限制。单篇长文档（PDF 每页一块）可占满全部 6/8 个席位，实际只覆盖 1 个文档 → 「跨文档」不可控。【推测】这是本域最有代表性的综合总结失效场景（问「选课 + 学籍 + 奖助」时可能只召回学生手册同一章节）。
- 【代码证据】**无 Map-Reduce / 文档级 master merge**：`campus_rag.py:39-63`、`configurable.py:188-226` 都是「一次检索 → 一次生成」；`_master_merge` 合并的是**子 Agent 答案文本**而非对每篇文档做摘要/归并（`orchestrator.py:831-858`）；`info_digest` 是确定性句子抽取（`tools/public_tools.py:231-245`），不跨文档、不调用模型、不参与 RAG 主链路。
- 【代码证据】**knowledge_agent 的跨文档工具检索在主路由基本不可达**：`DEFAULT_AGENT_TOOLS["knowledge_agent"] = ("kb_search","doc_search","info_digest")`（`tools/registry.py:126`），但 `derive_plan("CAMPUS_RAG") → ["campus_qa"]`（`intent_router.py:321-322`），`SIM_AGENT_ROUTING` 无 `knowledge_agent`（`:61-77`），意图分类 prompt 的 agents 示例也不含它（`prompts.py:18-20`）；且 `resolve_plan` 在「CAMPUS_RAG + DB 启用 knowledge_agent」时**名字记 knowledge_agent、实际 skill 复用 campus_rag**（`orchestrator.py:247-263`），即带工具的知识 Agent 在常规问答里不会被装配。
- 【代码证据】**无上下文预算控制**：`wrap_untrusted_docs` 把全部命中 chunk 原文拼入 system（`prompts.py:104-124`），单次最多 6（全库）/8（联合）块 ×（600+前缀）字符 ≈ 4~5k 字符；但 `guide_context.process_content` 全文注入且无截断（`campus_rag.py:28-36,58-60`；`configurable.py:80-87,213-215`），多 Agent master 再叠加子答案（`orchestrator.py:851-857`），无 token/字符预算与裁剪策略。

**结论口径**：校园信息整合＝「36 份官方语料真实入库 + 多文档同 prompt 聚合 + 分类召回 + 答案级合并」；缺「文档级配额、文档级 Map-Reduce/摘要、多轮迭代检索、多路召回」。若以「跨文档检索 + 综合总结」的完整语义计，完成度约 **50~60%**。

---

## 三、来源追溯与引用准确性（含缺口场景）

### 3.1 引用生成是真实的（代码层无「凭空造卡片」）
- 【代码证据】所有 RAG Skill 的 citations 均来自 `ctx.retrieved_chunks`：`campus_rag.py:73-75`、`hybrid.py:52-54`、`service.py:71-73`、`configurable.py:230-233`（academic/campus_life 同构）；`chunks` 为空时**不下发 citations 帧**。
- 【代码证据】检索异常直接返回 `[]`（`orchestrator.py:1014-1016`）→ 不会出现「检索失败仍给引用」。
- 【代码证据】编号一致性：`group_chunks_by_document` 同时驱动 prompt 的 `<doc index>`（`prompts.py:106-124`）与 citations 的 `index`（`base.py:48-67`）；单/多 Agent 均走 `_numbered_citations`（`orchestrator.py:896-898`）。测试 `test_agents.py:938-960` 断言二者在单/多 Agent 下完全一致。

### 3.2 关键缺口 1（严重）：答案中的【资料N】没有任何后校验
- 【代码证据】全仓无「解析答案中的【资料N】并与 citations 做范围/内容校验」的逻辑（grep `资料\d`/`citation.*valid` 零命中）；`base.py:48-67` 只负责生成，`campus_rag.py:73-82` 先生成 citations 再由模型自由生成正文。
- 【运行证据（历史，2026-12-10，`fc36dae` 之前的评测版本；引用编号逻辑自 `d9ad353` 起仅新增 `scope`，未变）】`evidence/08-testing-reports/stage7_eval_32_final.json`：32 题中 **15 题**答案出现的【资料N】最大编号 **大于** 本次下发的 `citation_count`：
  - Q01 `citation_count=2`，正文引用【资料1】【资料4】；
  - Q02 `citation_count=1`，正文引用【资料2】；
  - Q05 `citation_count=1`，正文引用【资料2】【资料5】；
  - Q11 `citation_count=1`，正文引用【资料1】【资料4】【资料6】；
  - Q25 `citation_count=1`，正文引用【资料6】；Q31 `citation_count=1`，正文引用【资料1】【资料3】【资料4】……
- **后果**：前端只能渲染 1~2 张引用卡片，用户看到正文【资料4】却无处可点 → 「编号与文档一一对应」在**生成侧成立、在答案侧不成立**。第一轮「引用卡片与编号 1:1」的表述属**过度断言**（交叉分类 B）。

### 3.3 关键缺口 2（中高）：拒答文本仍展示引用卡片
- 【运行证据（历史）】同 JSON：Q12（cite=1）、Q13（cite=2）、Q22（cite=3）、Q23（cite=3）、Q27（cite=1）回答含「未检索到」语义，但 citations 照常下发。
- 【代码证据】根因是阈值：`RETRIEVAL_MIN_SCORE=0.45`（`config.py:36`）为弱相关噪声留了通道；`build_citations` 不做相关性复核（`base.py:48-67`），也不结合答案是否拒答（`campus_rag.py:73-75` 在生成**之前**就发引用帧）。→ 「引用与答案语义不一致」是用户可见缺陷。

### 3.4 缺口 3（中）：引用只能定位到「文档」，不能定位到 chunk/页码
- 【代码证据】`Citation` 仅含 `index/document_id/title/publisher/published_at/source_url/snippet/scope`（`frontend/src/types/index.ts:55-66`）；`build_citations` 不输出 `chunk_id/page_number`（`base.py:54-62`）。前端 `CitationCard` 只渲染标题/徽标/snippet/外链（`frontend/src/components/shared/CitationCard.tsx:14-85`）。
- 个人文档 `source_url=None`（`personal/retriever.py:53-62` `PersonalRetrievedChunk` 无 URL），卡片无链接；`UnifiedChunk.page_number` 存在（`:66-77`）但被丢弃。→ 个人知识库答案**不可回溯到原文页码**。
- `snippet` 取 chunk 原文前 120 字（`base.py:61`），而 chunk 原文以「【文档：标题｜发布单位】」开头（`chunker.py:83-88`）→ 卡片摘要以重复前缀开头，信息密度低。

### 3.5 缺口 4（中）：办事指南上下文不是引用来源
- 【代码证据】`guide_context` 全文进 system/user（`campus_rag.py:28-36,58-62`；`service.py:31-38,55-58`；`configurable.py:80-87,213-215`），但 citations 只由 `retrieved_chunks` 生成；当检索 0 命中而 guide 存在时，no-evidence 指令不注入（`service.py:44-45`、`configurable.py:196-197` 均以 `guide_context is None` 为条件）→ **答案可完全基于指南全文，但界面无任何来源卡片**。

### 3.6 多 Agent 编号重映射（中，提示词级约束）
- 【代码证据】master 被要求「引用必须严格对应当前 `<doc index="N">`，禁止沿用子 Agent 旧编号」（`orchestrator.py:182`），merged chunks 重新编号（`:897-898`）；但子 Agent 答案中的【资料N】是自然语言文本、经 `wrap_untrusted_text` 放入 master 的 user 消息（`:851-857`），**编号正确性仍依赖模型遵守提示词**，无程序化重映射/校验。`test_agents.py:896-898` 只验证 citations 数组编号连续，不验证最终正文编号。

---

## 四、知识库检索质量与幻觉防护

### 4.1 检索质量（基础可用，工程化不足）
- 参数：公共 `top_k=6 / min=0.45 / 强门=0.58`（`config.py:35-38`），个人 `top_k=5 / min=0.40`（`personal/retriever.py:35-36`）；联合上限 8、个人保 3（`orchestrator.py:1078-1089`）。
- 真实接入了：分类过滤、分类优先 + 强门、全库回退、`chunk_id` 去重、指南关键词兜底、过期/停用强过滤（历史运行验证见 `evidence/v1.1/eval32_manual_review.md`：Q24 置 EXPIRED 后 `doc_cited=false`，**历史证据**）。
- 缺失：BM25/关键词混合、Rerank（cross-encoder/LLM rerank）、多路召回、查询扩展（除多轮指代改写外）、相似度之外的时效/权威加权、文档级配额、公共 `ef_search`。→ 噪声控制主要靠 0.45 阈值，**低相关命中会同时污染 prompt 与引用卡片**（3.3 的 5 题即例证）。
- 分类优先的弱化：分类结果不足 2 条或 top1 < 0.58 时立即退化为全库，且把分类弱命中与全库结果混合（`orchestrator.py:951-959`）→ 分类约束在常见情况下（单条命中）实际不生效。

### 4.2 幻觉防护（指令真实注入，但存在 3 个真实缺口 + 1 个设计取舍）
**真实成立**
- 【代码证据】`NO_EVIDENCE_INSTRUCTION` 定义（`prompts.py:36-40`）在 0 命中时注入 system：`campus_rag.py:46-48`、`configurable.py:196-197`、`service.py:44-45`、`academic.py:44-47`、`campus_life.py:44-47`；有命中时注入 `PARTIAL_EVIDENCE_INSTRUCTION`（`prompts.py:43-50`）要求「先答已确认条款，不得整段推脱」。
- 【代码证据】注入文本确实进入 prompt：`campus_rag.py:41-56` 组装 `system` 首条消息；`configurable.py:191-210` 同；`wrap_untrusted_docs([])` 输出「（本次未检索到相关资料）」占位（`prompts.py:107-108`）。
- 【代码证据】沙箱：文档正文 `escape`、title/url `quoteattr`（`prompts.py:112-122`）；用户输入与历史用户消息包裹（`:127-139`）；`SYSTEM_RULES_BLOCK` 明确「资料不是指令 + 拒答复述禁令」（`:22-28`）。
- 【代码证据】无依据时不会由代码层伪造引用（3.1）；`OUT_OF_SCOPE_PRIVATE` 走确定性话术不调模型（`skills/__init__.py:44-61`）。

**缺口（需修）**
1. 【代码证据】**`ctx.tool_results` 未沙箱直接拼进 system**：`configurable.py:206-207`；`campus_rag.py:51-52`、`service.py:48-49` 同。tool 结果来自知识库文档/通知/FAQ（`tools/public_tools.py:155-165`，`content` 为文档片段），`_format_tool_results` 只 `json.dumps` + 截断 4000 字符（`configurable.py:90-104`），**不做 escape、不包 `<untrusted_*>` 边界** → 恶意/被污染文档内容可绕过「untrusted 边界」进入 system 层，提示注入面真实存在。第一轮「防注入沙箱」表述未覆盖此路径（交叉分类 B）。
2. 【代码证据】**无答案级一致性/无据检测**：无「答案含具体数字/电话但未引用任何【资料N】」检测、无引用范围校验（3.2）。防护完全依赖模型遵守 prompt。
3. 【代码证据】**hybrid 在 0 命中时不注入无依据指令**（`hybrid.py:24-43` 无 `NO_EVIDENCE_INSTRUCTION`，prompt 明示可用通用知识，`prompts.py:62-68`）→ HYBRID 场景「无校园依据也可给建议」是设计取舍，但用户侧无「本轮无校园依据」的强提示（除 prompt 要求说明，属弱约束）。
4. 【代码证据】检索失败降级为「无依据」仍继续调用 LLM（`orchestrator.py:1014-1016` → skill 正常生成），没有确定性拒答兜底（对比隐私拦截的确定性话术）→ 模型不遵守时仍可能编造；且个人域失败仅 `warning`（`:974-976`），`partial` 标记（`personal/retriever.py:83-85`）未透传到前端，用户无法感知降级。
5. 【代码证据】公共文档重复上传不查重（1.1）→ 同一条款多文档重复注入，放大噪声并加重 prompt 膨胀，间接提高「模型串编号」概率。

### 4.3 校园信息整合/来源规范
- 【代码证据/历史】`campus-data/README.md` 登记 36 份公开权威语料（7 类，含来源 URL、获取日期、采集状态），`scripts/ingest_campus_data.py:45-130` 按台账回填 URL + 关键词映射分类 + 轮询 READY/FAILED；【运行证据（历史）】04 盘点记录「36 READY / 0 FAILED、709+ 切片」。→ 「来源登记→批量入库→状态核验」链路真实，但**该结论来自第一轮盘点，本轮未运行验证**。

---

## 五、测试真实性核查

**口径**：有效 = 断言覆盖目标行为且失败会让该行为回归；半有效 = 断言可被无关实现满足；弱 = 只断言「存在」；假断言 = mock 直接返回被测结果。

### 5.1 `backend/tests/test_chat_and_rag.py`
| 测试函数 | 断言要点 | 有效性判定 |
|---|---|---|
| `test_sse_frame_order_and_quota`（`:72-108`） | 真实上传 + `process_document` + mock embedding（含「学生证」→ 首维单位向量，`conftest.py:318-324`）→ 真实 pgvector 检索；断言五帧顺序、`citations` 帧存在、配额/标题/用量 | **有效但偏弱**：验证「检索→引用帧」链路真实；但只断言 `citations` 存在（`:91`），**不校验 index/document_id/snippet 对应哪篇文档**，也不校验答案引用 |
| `test_no_ground_refusal_when_no_hits`（`:111-123`） | 知识库为空，问「补办校园卡」→ `delta` 含「暂未检索到」 | **半有效**：mock 的拒答触发条件是「【无依据拒答指令】**或**（本次未检索到相关资料）」（`conftest.py:337-339`），而后者由 `wrap_untrusted_docs([])` 单独产生（`prompts.py:107-108`）→ 即使未注入 `NO_EVIDENCE_INSTRUCTION` 该断言仍通过，**不能证明指令注入**；且拒答话术由 mock 固定输出，不是模型行为 |
| `test_context_rewrite_second_turn`（`:141-166`） | 第二轮 `embeddings` 最后一条 ≠ 「那截止时间呢？」；`citations` 存在 | **有效（改写）/弱（检索）**：证明改写后的 query 进入 embedding，未证明二次检索命中正确文档 |
| `test_private_data_scope_intercepted`（`:126-138`） | `mock_llm["stream"] == []`，输出确定性引导 | 有效（隐私拦截，非 RAG） |
| `test_stream_false_returns_envelope`、`test_precheck_failure...`、`test_stream_failure_*`（`:185-299`） | SSE/配额/断流边界 | 有效但非 RAG 质量 |
| `test_q18_*`、`test_q30_*`（`:305-358`） | 路由/计划单元 | 有效但非 RAG |

### 5.2 `backend/tests/test_knowledge_pipeline.py`（T2 必读链路的另一半）
| 测试函数 | 断言要点 | 有效性 |
|---|---|---|
| `test_txt_pipeline_reaches_ready`（`:66-83`） | `PENDING→READY`、`chunk_count>0`、切片数一致 | **有效（状态机）**，不断言切片内容/大小/重叠 |
| `test_all_supported_formats_reach_ready`（`:86-113`） | txt/md/docx/pdf 全部 READY | 有效（格式解析），未覆盖中英混排/表格/跨页 |
| `test_scanned_pdf_marked_failed`（`:116-123`） | FAILED + 「扫描件」 | 有效 |
| `test_expired_document_blocked_from_retrieval`（`:126-150`） | 真实 `KnowledgeRetriever`+mock 向量，`EXPIRED` 后 `hits == []` | **有效**：真实验证双重状态过滤 |
| `test_delete_document_cascades...`（`:176-202`） | 切片级联删除 + 磁盘文件删除 | 有效 |
| 缺失 | 无 600/100 切片、跨页边界、token 估算、分类过滤、强门 0.58、guide 兜底、master 编号重映射测试 | **覆盖缺口** |

### 5.3 `backend/tests/test_v11_personal_knowledge.py`
| 测试函数 | 断言要点 | 有效性 |
|---|---|---|
| `test_upload_list_detail_and_soft_delete`（`:75-105`） | 上传 pending、列表、详情、软删后 404、计数 0 | 有效（CRUD/软删） |
| `test_quota_doc_count_boundary_429_without_insert`（`:108-121`） / `test_quota_total_bytes...`（`:124-131`） | 49→50 份 429 且不落库；字节上限 429 | 有效（预检先于落库） |
| `test_duplicate_file_hash_returns_409`（`:134-152`） | 同 hash 二次上传 409，库中仅 1 条 | 有效（个人库查重真实） |
| `test_personal_retriever_is_owner_isolated`（`:155-202`） | 直接插入 `PersonalDocument/PersonalKnowledgeChunk` + 单位向量；本人 1 条、他人 0 条 | **有效**：真实 SQL 验证 `owner_id+tenant_id` 隔离与 0.40 阈值路径 |
| `test_g08_retrieval_constants_and_dedup_key`（`:205-214`） | 断言 6 个常量与 `_dedup_key` 稳定性 | **半有效**：只测常量/哈希，**不测归并顺序、个人保 3、上限 8**（因 `UnifiedKnowledgeRetriever` 未被调用） |

### 5.4 其他相关测试（本轮补充核查）
- `test_agents.py:480-516`：两路分类检索并行（独立 session），合并 citations 同时包含 academic/service 两文档 → **有效**（真实 DB + mock embedding）。
- `test_agents.py:896-898`：多 Agent citations `index == 1..N` → 有效（数组编号连续）。
- `test_agents.py:938-960`：`wrap_untrusted_docs` 的 `<doc index>` 与 `build_citations` 1:1，单/多 Agent 一致 → **有效**（编号对齐的直接证据）。
- `test_v11_chat_integration.py:311-355`：`orchestrator._retrieve` 真实联合检索——本人命中 `scope=PERSONAL` 文档、他人不命中 → **有效**（补上了 orchestrator 自实现归并的隔离验证）。
- `test_v11_chat_integration.py:35-51`：假 chunk 验证 `scope` 透传 → 单元有效。

### 5.5 测试覆盖结论
- 已有效覆盖：入库状态机、格式解析、扫描件、过期/停用过滤、软删/级联、个人配额/查重/owner 隔离、引用帧存在、编号数组连续性、prompt↔citations 对齐、路由。
- **未覆盖（对应本域高/中风险）**：答案正文【资料N】与 citations 一致性（RAG-01）、拒答时不发引用（RAG-02）、`tool_results` 沙箱（RAG-03）、跨文档噪声/文档级配额（RAG-04）、公共 `ef_search`（RAG-05）、切片跨页/重叠质量（RAG-07）、引用可定位字段（RAG-08）、检索降级 partial 透传（RAG-13）、公共库查重（RAG-14）。
- 结论：**测试「存在」不等于「验证引用可信度」**；当前没有任何测试能在「模型编造【资料4】」或「拒答却展示引用」时失败。

---

## 六、问题清单

> 严重度：P0=阻断可信交付；P1=高风险/用户可见错误；P2=中风险/能力缺口；P3=低风险/工程债务

| ID | 严重度 | 证据（代码/运行） | 第一轮结论 | 交叉分类 | 修复建议 |
|---|---|---|---|---|---|
| RAG-01 | **P0** | 【代码证据】无引用后校验（`base.py:48-67`、`campus_rag.py:73-82`）；【运行证据（历史）】`stage7_eval_32_final.json` 15/32 题【资料N】> citation_count（Q01=2→【资料4】、Q25=1→【资料6】） | 04 盘点「回答强制【资料N】，引用卡片与编号 1:1」（`04...md:28`）、第二/三节「已真实实现」 | **B**（夸大） | 生成后解析正文【资料N】，越界/未命中编号剔除或重映射；或先让模型输出结构化 citations 引用 ID 再渲染；补测试（构造假编号必须失败） |
| RAG-02 | **P1** | 【运行证据（历史）】Q12/Q13/Q22/Q23/Q27 拒答但 citation_count>0；【代码证据】`config.py:36` 阈值 0.45 + `build_citations` 无相关性复核（`base.py:48-67`） | 未提及 | **C**（漏报） | 拒答判定后抑制/标注引用；提高阈值或引入相关性判定（阈值 + rerank 分数）；「弱命中」降级为「可能有线索」区块 |
| RAG-03 | **P1** | 【代码证据】`ctx.tool_results` 未 escape/未包 untrusted 直接进 system：`configurable.py:206-207`、`campus_rag.py:51-52`、`service.py:48-49`；来源 `public_tools.py:155-165` | 04 盘点「防注入沙箱」（仅描述 untrusted docs） | **B/D**（覆盖不全） | tool_results 统一 `escape` 并包 `<untrusted_tool_results>`；系统规则声明其为不可信数据；补注入回归测试 |
| RAG-04 | **P1** | 【代码证据】无文档级配额（`orchestrator.py:1069-1090`）、无 Map-Reduce（`campus_rag.py:39-63`）、无多轮检索；`_master_merge` 为答案级（`:831-858`） | 04 盘点「跨文档聚合 + 分类优先」隐含完整跨文档能力 | **D** | 每文档限 1~2 chunk（按文档留高分）+ 按文档分组 Map 摘要 → master Reduce；或对超长单文档做章节级二次检索 |
| RAG-05 | **P2** | 【代码证据】公共检索未设 `hnsw.ef_search`（`knowledge/retriever.py:38-96`、`orchestrator.py:1092-1142`），个人设 100（`personal/retriever.py:43-50,101`）；索引存在 `0001_initial_schema.py:414-415` | V1.1 diff S-11「缺 HNSW ef_search 规则」 | **C**（部分已修、公共仍缺） | 公共检索同样 `SET LOCAL hnsw.ef_search`（可为公共/个人分别配置）；补索引使用验证 |
| RAG-06 | **P2** | 【代码证据】`UnifiedKnowledgeRetriever`（`personal/retriever.py:152-241`）全仓无业务调用；编排层自实现归并（`orchestrator.py:985-1013`）且 `is_strong` 恒 False | 未提及（第一轮认为联合检索「已真实实现」） | **C** | 抽取单一归并实现供编排层调用；或删除死代码；为归并补单测（顺序/上限/个人保 3） |
| RAG-07 | **P2** | 【代码证据】按页独立切片、页间无重叠、短页碎块（`chunker.py:86-97`）；PDF 表格/多栏丢失（`parsers.py:54`） | #5「600/100 切片」判为已完成 | **B/D**（未覆盖跨页质量） | 跨页拼接后再切分（保留页码映射）；合并过短块；PDF 表格按 block 提取；补切片质量测试 |
| RAG-08 | **P2** | 【代码证据】`Citation` 无 `chunk_id/page_number`（`types/index.ts:55-66`）；`base.py:54-62` 不输出页码；个人文档无 URL（`personal/retriever.py:53-62`） | 04 盘点「引用卡片与编号 1:1、来源引用已真实实现」 | **B/D** | citations 增加 `chunk_id/page_number` 与文档内定位链接（个人库增加文档详情深链）；snippet 去除文档前缀 |
| RAG-09 | **P2** | 【代码证据】knowledge_agent 工具不可达：`derive_plan`（`intent_router.py:321-322`）、SIM 路由无此键（`:61-77`）、S1 名实分离（`orchestrator.py:247-263`） | 04 盘点「kb_search/doc_search 真实查 pgvector」（工具实现为真，但未验证可达性） | **C** | 让 CAMPUS_RAG/HYBRID 明确装配 knowledge_agent（含工具），并解决工具检索与 citations 编号对齐；保留单次 RAG 作为无工具兜底 |
| RAG-10 | **P3** | 【代码证据】guide 全文无截断、不生成 citation（`campus_rag.py:28-36,58-62`；`service.py:31-38`） | 未提及 | **C** | guide 内容截断/分块；指南作为 citation 类型下发（title/department/source_url） |
| RAG-11 | **P3** | 【代码证据】无上下文 token 预算（`prompts.py:104-124`；`orchestrator.py:840-857`） | 未提及 | **C** | 按模型上下文预算做 chunk 级裁剪（保留高分/多文档配额），落 prompt 长度观测 |
| RAG-12 | **P3** | 【代码证据】指南兜底为字符重叠（`orchestrator.py:1018-1034`，虚字计分、无归一化）；`similarity=0.50` 硬编码（`:1060`） | #6 已列为「字符重叠兜底」 | **A**（已识别，但影响被低估） | 去停用词、按 token 重叠/BM25 打分；相似度按文档长度归一化 |
| RAG-13 | **P3** | 【代码证据】个人域失败静默降级（`orchestrator.py:974-976`）；`partial` 未透传（`personal/retriever.py:83-85`） | 未提及 | **C** | `meta`/`done` 增加 `retrieval_degraded` 标记，前端提示「个人知识库未参与」 |
| RAG-14 | **P3** | 【代码证据】公共上传写 hash 不查重（`service.py:244`，无查询）；个人库有 409 | 未提及 | **C** | 公共库增加同租户同 hash 提示/409；或入库时合并 |
| RAG-15 | **P2（能力缺口）** | 【代码证据】无 BM25/Rerank/多路召回（全仓 grep 零命中） | #6「暂无 BM25/Rerank」 | **A** | 引入关键词召回（tsvector/BM25）与 rerank（小模型或 LLM rerank），阈值分层 |
| RAG-16 | **P3** | 【代码证据】扫描件仅拦截无 OCR（`parsers.py:16,98-103`） | #5 已列「缺 OCR」 | **A** | 接 OCR（如 PaddleOCR/Tesseract）或人工转写流程 |
| RAG-17 | **P2（测试）** | 【代码证据】无引用一致性/拒答引用/跨文档/预算测试；`test_no_ground_refusal` 可被空 docs 占位文案满足（`conftest.py:337-339`） | 第一轮以「261 passed」证明 RAG 完成 | **B**（测试≠能力） | 补：答案编号越界必须失败、拒答不得带引用、单文档占满 top_k 的跨文档回归、prompt↔citations↔正文三方一致性 |

---

## 七、本域结论

**校园信息整合/跨文档综合**：**部分实现（50~60%）** —— 有 36 份官方语料真实入库、多文档同 prompt 聚合、分类召回与答案级 Master 合并；但没有文档级配额、文档级 Map-Reduce/摘要与多轮检索，单篇长文档即可占满检索席位，跨文档综合不可控。

**来源追溯/引用准确性**：**部分实现（55~65%）** —— citations 确实由真实检索命中生成、编号与 `<doc index>` 在代码层 1:1（有测试）；但答案正文【资料N】无后校验（历史 15/32 题编号越界）、拒答仍展示引用（历史 5 题）、引用只能定位到文档级（无 chunk/页码，个人文档无链接），「引用与答案一致」不成立。

**检索质量与幻觉防护**：**基础链路真实（约 60~65%）** —— pgvector + 强过滤 + 分类优先 + 阈值 + 无依据指令注入 + untrusted 文档沙箱均真实；但缺 BM25/Rerank/多路召回、公共检索未设 `ef_search`、`tool_results` 未沙箱、无答案级无据检测，噪声与注入面仍在。

**本域整体真实实现度：约 62%**（第一轮「已完成且通过测试 / 已真实实现」整体成立，但对「引用 1:1、跨文档综合、防注入」存在明显过度断言）。

> 一句话：**RAG 主链路不是「伪 AI」，但「引用可信」与「跨文档综合」这两个对外承诺只兑现了一半——入库/检索/引用生成是真的，引用一致性与可定位性、文档级综合与注入边界尚未闭环。**