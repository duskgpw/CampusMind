# CampusMind 任务看板（task-board.md）

- 更新：2026-12-06（开工盘核：五容器恢复 healthy；清理 4 条 E2E mock 模型残留 → models=0 待真实 Key；语料 0/20；阶段 8 材料骨架已备 38/46；阶段 7 Step2 真实评测待 Key+语料）
- **审查门禁（V1.1 生效）**：自阶段 3 起每个 CM-* 模块任务完成后，必须先通过「Antigravity 独立审查 → CodeArts 修复 → Antigravity 复测」并由项目负责人验收，才可标记完成；审查记录存 `docs/quality-audit/module-NN/`。
- 状态：`✅ 已完成` / `🔄 进行中` / `⬜ 待启动` / `⛔ 阻塞`

## 阶段 1：需求与 PRD 确认（已完成）

| 任务 | 负责人 | 状态 | 交付物 |
|---|---|---|---|
| S1-01 需求源检查与差异裁决 | 主控 | ✅ | evidence/01-requirements/01_需求核对记录.md |
| S1-02 整理最终 PRD（冻结） | 主控 | ✅ | 01 项目需求与PRD/01_最终PRD_v1.1.md |
| S1-03 明确所有首版功能（18 项 P0） | 主控 | ✅ | 最终 PRD 第 3 章 |
| S1-04 拆分功能模块（13 模块） | 主控 | ✅ | 01 项目需求与PRD/02_功能模块表.md |
| S1-05 制定开发任务清单 | 主控 | ✅ | 01 项目需求与PRD/03_开发任务清单.md |
| S1-06 明确五个 Agent 工作边界 | 主控 | ✅ | evidence/03-agent-prompts/01_五Agent工作边界.md + agent-workspace/AGENTS.md |
| S1-07 规划后续架构设计任务 | 主控 | ✅ | 开发任务清单 §3（S2-01~S2-06） |
| S1-08 建立证据记录机制 | 主控 | ✅ | evidence/01-requirements/02_证据记录机制.md + evidence 十目录 |

## 阶段 2：架构设计与项目初始化（已验收通过 2026-12-05）

| 任务 | 负责人 | 状态 | 交付物 |
|---|---|---|---|
| S2-01 总体系统架构设计（A01，14 项） | 主控（架构） | ✅ | docs/architecture/01_系统架构设计.md |
| S2-02 独立架构审查（A02，12 项） | 主控（审查） | ✅ | docs/architecture/02_架构审查报告.md（结论：有条件通过 → M-01~M-03 已闭合） |
| S2-03 数据库设计冻结（18 表） | 后端 Agent（主控审核） | ✅ | docs/database/01_数据库设计.md（基线 16 + Agent 2 表） |
| S2-04 API 接口规范冻结 | 主控 + 后端/AI | ✅ | docs/API/01_API接口规范.md（基线 §1~§7 + §8 Agent 管理） |
| S2-05 Agent 架构与 RAG 流程设计 | AI 核心 Agent（主控审核） | ✅ | docs/architecture/03_Agent与RAG架构.md |
| S2-06 部署架构与技术决策记录 | 测试部署 Agent（主控审核） | ✅ | docs/architecture/04_部署架构与ADR.md（ADR-007 升级 + ADR-011/012） |
| CM-INIT-001 项目初始化与 Git 基线 | 后端+前端 | ✅ | Git 仓库初始化 + 5 次提交 + 标签 v0.1（证据：evidence/06-git-history） |

## 阶段 3：用户系统与前后端基础（已验收通过 2026-12-05，v0.2.4）

| 任务 | 负责人 | 状态 | 说明 |
|---|---|---|---|
| CM-INFRA-001 数据库补齐至 18 表 + Agent 种子 | 后端 B3 | ✅ | 487f2de（agent_registry/agent_run_logs/0002 迁移/五类种子） |
| CM-INFRA-002 安全底座契约验收 | 后端 B2 | ✅ | 10/10 核验，5 项修补（含 InvalidHashError、claims 校验） |
| CM-INFRA-003 前端底座契约验收 | 前端 D2 | ✅ | 9/9 核验，SSE CRLF 兼容 + 可选字段 |
| CM-CORE-001 认证/用户/审计 API 验收 | 后端 B2 | ✅ | P0 启动阻断已修复；末位管理员/防枚举 |
| CM-CORE-002 认证用户页面验收 | 前端 D2 | ✅ | 额度可空对齐、isError 提示、fetchMe catch |
| S3-04 模块自测 | 测试 E2 | ✅ | 语法 102 文件 0 错误 |
| module-01 独立审查（初审+复测） | Antigravity | ✅ | `retest-report.md` 通过（23 passed / tsc 0 / vite build 0 / 浏览器 6 步全过；NEW-P2-01 Toast 转入阶段 4 修复） |

## 阶段 4：校园业务模块（module-02，2026-12-05 项目负责人已验收）

- 签认依据：EV-0040（独立复测）及 EV-0039（纯净 `f4c0297`：专项 21 通过、全量 63 通过 / 1 失败）。唯一失败为知识库 PATCH，结转阶段 5 的 5-B；阶段 4 签认不代表全量测试通过。

| 任务 | 负责人 | 状态 | 说明 |
|---|---|---|---|
| S4-01 notices/guides（CM-BIZ-001） | 后端 B4 | ✅ | `get_published` 去 commit、RFC-002 合规、`list_*_for_ai` 只读查询 |
| S4-02 tickets（CM-BIZ-002） | 后端 I2 | ✅ | process/assign 审计 flush；RBAC/状态机核验全过 |
| S4-03 前端（CM-BIZ-003/004） | 前端 D4 | ✅ | NEW-P2-01 Toast 修复；页面契约核验 + tsc 0 |
| S4-04 纯净 Commit 实跑 | 测试部署 E3 | ✅ | 31f36b0：阶段4 12 passed；全量 54+1（1 项属阶段5）；tsc/build 0 |
| module-02 独立审查（初审→修复→复测） | Antigravity / 主控 | ✅ | 复测 **通过**（`retest-report.md`：10 项全部已修复，四层验证，建议验收 be2f512）；`f4c0297` 额外修正 P2-04 台账 + P1-01 分页回归（专项 21 passed） |
| P1 弹性（CM-EXT-001） | — | ⬜（不阻塞） | 教师申请审核/用量看板/教学模板 |

## 阶段 5：AI 网关/RAG/知识库（复测 3×P1 通过；页面三态证据已补；待真实联调与最终验收）

| 事项 | 状态 | 说明 |
|---|---|---|
| 06_阶段5开发计划 V1.1 | ✅ 有条件通过 | 顾问复审 #2；三条派单口径已入 S5 任务单 |
| S5-A 网关锁定 | ✅ | `21e6562`：net_guard 四路径 SSRF + 流式 8s 首正文/30s 共享；专项 22 passed |
| S5-B 知识库回归 | ✅ | `4846177`：refresh×2 + PATCH 序列化用例；专项 6 passed（对照复现 500 后修复） |
| S5-C 对话 SSE 边界 | ✅ | `f9f8922`：流前包络/流后 error 帧不发 done；专项 9 passed |
| S5-D 前端 AI 页 | ✅ | `e08d939`：终态帧优先；tsc 0 / build 0 |
| S5-E 纯净收口回归 | ✅ | `e08d939`：全量 **81 passed / 0 failed**、tsc/build 0（EV-0049） |
| 真实模型/Embedding 端到端 | ⚠️ 未验证 | 无 API Key → **不得据此签收**（7 项未验证清单见 S5-E 报告） |
| module-03 独立审查 | 🔄 复测通过 → 待真实联调与负责人终验 | 复测：3×P1 代码+离线回归通过（专项 39/39、全量 89/89）；**页面三态证据已补**（Playwright：ALL_STATES_DONE ok=True，state1/2/3 全绿含流式部分正文可见，截图 6 张，EV-0056）；前端中断原因区分 `297333d`；真实模型/Embedding 端到端**仍待 Key**（未验证，不得签收） |

## 阶段 6：五类业务 Agent 系统与 Agent 管理后台（module-04，2026-12-05 项目负责人已验收）

| 事项 | 状态 | 说明 |
|---|---|---|
| S6-A Agent 调度与执行日志 | ✅ | `b352887`：AgentRegistryService(DB 驱动) + AgentOrchestrator(单/顺序/并行≤2、轮次≤3、日志单事务) + 3 专业 Skill + service 增量；专项 8 passed |
| S6-B Agent 管理 API（§8） | ✅ | `b352887`：8 端点 + 内置保护/master 禁禁 + 审计 + main.py 装配；专项 9 passed |
| S6-C Agent 管理页 + 对话展示 | ✅ | `b352887`：AdminAgentsPage + 导航/路由 + ChatPage agents_involved；tsc/build 0 |
| S6-D 五案例验证 | ✅ | `115452e`：campus_qa/academic/campus_life/service/多Agent顺序 **5/5**；工作树与纯净 `115452e` 全量均 **111 passed/0 failed** |
| module-04 独立审查 | ✅ **项目负责人已验收（2026-12-05）** | 修复链 `3e17ed8`→`e846014`；轻量复测通过 + 顾问独立复核 100% 绿灯（专项 27 passed/全量 116 passed/tsc+vite 0）；最终基线 `e846014` 纯净全量 **118/0**（EV-0071） |
| 真实模型/Embedding 端到端 | ⚠️ 未验证 | 全阶段共同遗留（待负责人配 Key），不得据此签收 |

## 阶段 7：全链路测试与 AI 评测（Step2 环境就绪，待 Key 与语料）

| 事项 | 状态 | 说明 |
|---|---|---|
| Step1 路由修复（Q18/Q30） | ✅ | `c7aee50`：多轮指代旁路修复 + SERVICE_GUIDE×LIFE→service+campus_life + 七分类 Prompt + 3 回归 |
| Step1 并发/安全测试 | ✅ | `9d044eb` `test_stage7_qa` **6 passed**：10 独立账号并发零 429/5xx、单账号第 7 次 429、403、跨用户隔离、单号并发唯一（EV-0076） |
| Step1 worker + E2E | ✅ | worker ARQ 注册 `process_document` 并连 Redis；Playwright 三态 `ALL_STATES_DONE ok` |
| Step1 语料采集 | ⚠️ **0/20（网络受限）** | `*.ynufe.edu.cn` 沙箱与宿主出口均阻断（ECONNRESET）；待联网补采；扫描件负例 PDF 已合成 |
| **Step2 环境就绪（第一棒）** | ✅ | `c3346ca`：真实全栈 **api:8000 + worker(ARQ) + web:5173**（禁 mock）Up；**7 分类 + 4 办事指南**幂等预置；管理员 `admin@ynufe.edu.cn / Admin123456`；`scripts/ingest_campus_data.py` 就绪；health healthy（EV-0079） |
| Step2 32 题真实评测 + 阶段5遗留 7 项核销 | ⏸ 待负责人 | 负责人填 DeepSeek+百炼 3 条 Key + 投语料至 `campus-data/files/` → 主控一键 ingest + 32 题评测 |
| 阶段 8 部署与比赛材料 | 🔄 材料骨架已备（待 Key/语料/上云） | 部署加固 `c8ec0fe`；`46项验收总核对表初稿`（38/46 已验证）+ `演示脚本与PPT大纲` 已归档（EV-0081/0082）；待 32 题真实评测 → 上云 G-01~04 → 补 G-06~08 |

## 部署底座加固（阶段 8 前置，2026-12-05）

| 事项 | 状态 | 说明 |
|---|---|---|
| Caddyfile root P0 修复 | ✅ | `c8ec0fe`：`root * /srv/frontend`；`caddy validate` Valid（修复公网首页 100% 404） |
| net_guard 禁环境代理 | ✅ | `trust_env=False`（防 HTTP(S)_PROXY 绕过 SSRF 目标绑定）；回归 39 passed |
| DB 连接池扩容 | ✅ | `pool_size=20, max_overflow=20, pool_timeout=30`（承载 25 路并发 SSE） |
| 真实选型与上云清单 | ✅ | `evidence/09-cloud-deployment/部署选型与加固记录_DeepSeek_百炼_香港.md`（DeepSeek `deepseek-chat` 主 + 百炼 `qwen-plus` 备/`text-embedding-v3` 1024 维 + 华为云香港 4C8G 免备案） |