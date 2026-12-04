# 阶段 5 AI 模型网关、RAG 与知识库开发计划（Diff-First 草案）

- 编制：主控 Agent｜提报对象：项目负责人 → 技术战略顾问审查（**先审后干**）
- 依据：CM-DIR-002 交付物 5；冻结契约 `agent-workspace/api-contract.md`、`docs/API/01_API接口规范.md`、`documentation/API_SPECIFICATION.md` §4/§7.2/§7.4、`docs/architecture/03_Agent与RAG架构.md`、ADR-006/007/010
- 状态：草案（未获审查通过前禁止阶段 5 大规模改码）

---

## 一、范围（CM-AI-001~004 + 安全加固 + 遗留隔离批次）

| 任务 | 范围 | 预研基线 |
|---|---|---|
| CM-AI-001 | AI 模型网关（主备容灾/连通测试）、每日配额与成本记账 | `modules/{ai_gateway,quotas}` 已实现 |
| CM-AI-002 | 知识库管理、ARQ 异步解析切片、pgvector 检索、扫描件告警、生命周期 | `modules/knowledge` + `worker.py` 已实现 |
| CM-AI-003 | Hybrid 意图路由、AgentSkill 底座、防注入受控 RAG、SSE 多轮对话、内置工具 | `modules/chat` 已实现 |
| CM-AI-004 | 前端 AI 页面（ChatPage/useSSEChat/引用卡片/额度徽章/后台知识库与模型配额页） | `frontend/src` 已实现并经阶段 3 底座验收 |
| CM-AI-000 | **S2-P2-01**：管理端模型 `base_url` SSRF 校验（协议仅 http/https、拦截回环/链路本地/私网/容器主机名） | 未实现（新增） |
| CM-AI-00X | **批次遗留**：`knowledge/service.py`（commit 后 `refresh(document)` 两处，属知识库域） | 工作区隔离中，本阶段纳入 |

## 二、契约 vs 现有实现差异清单（Diff-First）

| # | 冻结要求 | 现有实现 | 差异/动作 |
|---|---|---|---|
| D-05-01 | `base_url` 仅允许 `http(s)://` 且禁止内网/元数据地址（S2-P2-01） | 无校验 | **新增校验**（Pydantic validator + 测试） |
| D-05-02 | 网关主备：首包 8s 超时/429/5xx/连接错误切 BACKUP，流中断抛 503，每次尝试写 usage | 已实现（阶段 3 后复测 26 项全绿含网关） | 复核 + 真实上游联调（需可用模型 Key） |
| D-05-03 | RAG：上传→解析→扫描件判定→切片（600/100）→Embedding（1024 维批≤10）→检索强过滤→阈值 0.45→引用 | 已实现（pytest 中 knowledge 1 项失败即批次遗留 refresh 问题） | 修 `refresh(document)` + 上游 Embedding 真实验证 |
| D-05-04 | SSE 五帧 + meta.stage/agents 可选 + 无依据拒答 + 沙箱隔离 + 内置工具 | 已实现 | 复核；工具调用与执行日志对接阶段 6 |
| D-05-05 | 配额：分钟限流 + Asia/Shanghai 日配额 + ADMIN 豁免 + 策略缓存 | 已实现（26 项全绿） | 复核 |
| D-05-06 | 前端 AI 页：流式打字机、引用卡片、停止/中断、超额提示 | 已实现 | 契约复核 + Toast 修复联动验证（阶段 4 已修） |
| D-05-07 | 管理员模型 Key 掩码、AES 存储、测试连接 | 已实现 | 复核 + SSRF 联动 |

## 三、并行开发计划（审查通过后）

| 分支 | Agent | 任务 | 文件所有权 |
|---|---|---|---|
| 5-A | 后端 AI（新 Agent） | CM-AI-000 SSRF + CM-AI-001 网关/配额复核 | `modules/{ai_gateway,quotas}/**` |
| 5-B | 后端知识库（新 Agent） | CM-AI-002 知识库 + 批次遗留 refresh + worker | `modules/knowledge/**`、`worker.py` |
| 5-C | 后端对话（新 Agent） | CM-AI-003 路由/SSE/工具复核 | `modules/chat/**`（不含 agent 注册表，属阶段 6） |
| 5-D | 前端（新 Agent） | CM-AI-004 AI 页面契约复核 | `frontend/src/{pages/workspace/ChatPage,pages/admin/AdminKnowledgePage,pages/admin/AdminModelsQuotasPage,hooks/useSSEChat,components/shared/CitationCard,components/shared/QuotaBadge,api/chat,api/adminKnowledge,api/adminAi}` |

**并行度**：5-A/5-B/5-C/5-D 写集互斥可同时启动；阶段 6（五类 Agent 注册与调度）在 5-C 完成后作为 module-04。
**预计**：1.5~2 个工作日（预研复用 + 真实联调）。

## 四、验收标准

1. `pytest tests/test_knowledge_pipeline.py tests/test_ai_gateway_and_quotas.py tests/test_chat_and_rag.py` 全绿（含批次遗留 1 项转绿）；
2. SSRF 用例：私网/回环/`file://` 被拒绝；
3. 真实上游联调：至少 1 个真实模型 Key 完成「提问→流式→引用」；Embedding 真实入库与检索；
4. 前端 `tsc --noEmit && vite build` 退出码 0；
5. module-03 独立审查通过（Antigravity）。

## 五、风险与依赖

| 风险 | 缓解 |
|---|---|
| 真实模型/Embedding Key 不可用 | 项目负责人提供测试 Key；无 Key 时如实标记未验证，不以 mock 代替验收 |
| 阿里百炼 text-embedding-v3 1024 维兼容性 | 阶段 5 首次联调即验证维度与批量上限 |
| knowledge 批次遗留改动边界 | 本阶段专属 commit 携带，不混入阶段 4 |
| 服务器资源（本地向量检索性能） | 5 万切片内 P95<150ms 目标，超限降 top_k |