# CampusMind 证据索引（evidence-index.md）

> 每份证据登记：编号/时间/类型/文件/关联任务/责任人/状态。证据只增不改，更正以追加记录。

| 编号 | 日期时间 | 类型 | 文件路径 | 关联任务 | 责任人 | 状态 |
|---|---|---|---|---|---|---|
| EV-0001 | 2026-12-04 | REQ | `evidence/01-requirements/01_需求核对记录.md` | S1-01 | 主控 Agent | 已归档 |
| EV-0002 | 2026-12-04 | REQ | `01 项目需求与PRD/01_最终PRD_v1.1.md` | S1-02 | 主控 Agent | 已归档（已冻结） |
| EV-0003 | 2026-12-04 | REQ | `01 项目需求与PRD/02_功能模块表.md` | S1-04 | 主控 Agent | 已归档 |
| EV-0004 | 2026-12-04 | REQ | `01 项目需求与PRD/03_开发任务清单.md` | S1-05/S1-07 | 主控 Agent | 已归档 |
| EV-0005 | 2026-12-04 | REQ | `01 项目需求与PRD/04_需求验收标准.md` | S1-03 | 主控 Agent | 已归档 |
| EV-0006 | 2026-12-04 | DOC | `evidence/01-requirements/02_证据记录机制.md` | S1-08 | 主控 Agent | 已归档 |
| EV-0007 | 2026-12-04 | PROMPT | `evidence/03-agent-prompts/01_五Agent工作边界.md` | S1-06 | 主控 Agent | 已归档 |
| EV-0008 | 2026-12-04 | DECISION | `agent-workspace/architecture-decisions.md`（ADR-001~004） | S1-01 | 主控 Agent | 已归档 |
| EV-0009 | 2026-12-04 | LOG | `agent-workspace/daily-report.md`（D1 日报） | 阶段 1 | 主控 Agent | 已归档 |
| EV-0010 | 2026-12-04 | DOC | `documentation/CampusMind_全流程开发操作手册_V1.0.txt`（手册提取文本） | S1-01 | 主控 Agent | 已归档（来源：用户提供 .doc） |
| EV-0011 | 2026-12-04 | DOC | `documentation/CampusMind_全流程开发操作手册_V1.1.txt`（增补第十章补充：独立 AI 质量审查与复测机制） | 手册升级 | 主控 Agent | 已归档（现行执行依据） |
| EV-0012 | 2026-12-04 | DOC | `documentation/CampusMind_独立AI质量审查机制_源文本.txt`（用户提供源文档提取） | 手册升级 | 主控 Agent | 已归档 |
| EV-0013 | 2026-12-04 | ARCH | `docs/architecture/01_系统架构设计.md` | S2-01 | 主控 Agent | 已归档 |
| EV-0014 | 2026-12-04 | ARCH | `docs/architecture/02_架构审查报告.md` | S2-02 | 主控 Agent | 已归档 |
| EV-0015 | 2026-12-04 | ARCH | `docs/database/01_数据库设计.md`（18 表冻结） | S2-03 | 后端 Agent | 已归档 |
| EV-0016 | 2026-12-04 | ARCH | `docs/API/01_API接口规范.md`（§8 Agent 管理） | S2-04 | 主控 Agent | 已归档 |
| EV-0017 | 2026-12-04 | ARCH | `docs/architecture/03_Agent与RAG架构.md` | S2-05 | AI 核心 Agent | 已归档 |
| EV-0018 | 2026-12-04 | ARCH | `docs/architecture/04_部署架构与ADR.md`（ADR-007 v2/011/012） | S2-06 | 测试部署 Agent | 已归档 |
| EV-0019 | 2026-12-04 | GIT | `evidence/06-git-history/20261204_v0.1_git-log.md`（5 commit + tag v0.1） | CM-INIT-001 | 主控 Agent | 已归档 |
| EV-0020 | 2026-12-04 | PROMPT | `evidence/03-agent-prompts/S3-阶段3任务说明.md` | S3-01~04 | 主控 Agent | 已归档 |
| EV-0021 | 2026-12-04 | TEST | `evidence/08-testing-reports/阶段3_模块自测报告.md` | S3-04 | 测试部署 Agent | 已归档（含未验证清单） |
| EV-0022 | 2026-12-04 | CODEAUDIT | `docs/quality-audit/module-01/development-summary.md` | module-01 | 主控 Agent | 已审查（复测通过，见 EV-0028） |
| EV-0023 | 2026-12-04 | GIT | 提交 487f2de（后端 14 文件）+ fdbd5a4（前端 6 文件） | 阶段3 | 主控 Agent | 已归档 |
| EV-0024 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-01/initial-audit-report.md` + `docs/quality-audit/stage-02/initial-audit-report.md`（Antigravity 初审：不通过，P0×3/P1×6/P2×4） | module-01 / 阶段2 | 项目负责人侧 Antigravity | 已归档 |
| EV-0025 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-01/fix-record.md`（P0-P2 收口修复记录） | module-01 | 主控 Agent | 已归档 |
| EV-0026 | 2026-12-05 | GIT | Commit `8477370`（批次 A：44 文件，阶段2/3 修复专属；`git show --stat` 零混入批次 B） | 阶段2/3 修复 | 主控 Agent | 已归档 |
| EV-0027 | 2026-12-05 | REQ | `01 项目需求与PRD/05_阶段4开发计划_DiffFirst.md`（Diff-First 计划，RFC-001/002 已批准） | 阶段4 计划 | 主控 Agent | 已批准并修订（CM-DIR-002） |
| EV-0028 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-01/retest-report.md` + `docs/quality-audit/module-01/screenshots/`（Antigravity 第二轮复测：**通过**） | module-01 / 阶段3 | 项目负责人侧 Antigravity | 已归档（阶段3门禁关闭） |
| EV-0029 | 2026-12-05 | GIT | Commit `31f36b0`（阶段4：7 文件纯净，零混入 knowledge/service.py） | 阶段4 | 主控 Agent | 已归档（v0.3） |
| EV-0030 | 2026-12-05 | TEST | `evidence/08-testing-reports/阶段4_模块自测报告.md`（基于纯净 31f36b0：12 passed / 全量 54+1 / tsc 0 / build 0） | S4-04 | 测试部署 Agent | 已归档 |
| EV-0031 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-02/development-summary.md` | module-02 | 主控 Agent | 已审查（复审通过，见 EV-0040） |
| EV-0032 | 2026-12-05 | DOC | `campus-data/README.md`（20 条公开语料台账） | S4-04 线A | 测试部署 Agent | 已归档（含于 31f36b0） |
| EV-0033 | 2026-12-05 | REQ | `01 项目需求与PRD/06_阶段5开发计划_DiffFirst.md`（V1.0→V1.1 修订稿） | 阶段5 计划 | 主控 Agent | V1.1 有条件通过（见 EV-0042） |
| EV-0034 | 2026-12-05 | GIT | Commit `be2f512`（module-02 审查修复：14 文件，零混入 knowledge/service.py） | 阶段4 修复 | 主控 Agent | 已归档（v0.3.1） |
| EV-0035 | 2026-12-05 | TEST | `evidence/08-testing-reports/阶段4修复_复跑报告.md`（基于纯净 be2f512：两文件 18 passed / 全量 60+1 / tsc 0 / build 0） | R4-03 | 测试部署 Agent | 已归档 |
| EV-0036 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-02/initial-audit-report.md` + `fix-record.md` + `screenshots/`（初审 4×P1+4×P2+2×P3，全部修复） | module-02 | Antigravity / 主控 Agent | 已归档 |
| EV-0037 | 2026-12-05 | PROMPT | `evidence/03-agent-prompts/S4R-module02修复任务说明.md` | R4-01~03 | 主控 Agent | 已归档 |
| EV-0038 | 2026-12-05 | GIT | Commit `f4c0297`（独立修复：P2-04 台账对齐 + P1-01 分页回归，恰 4 文件） | R4-04 | 主控 Agent | 已归档（v0.3.2） |
| EV-0039 | 2026-12-05 | TEST | `evidence/08-testing-reports/阶段4_P1-01分页回归_purecommit报告.md`（纯净 f4c0297：专项 21 passed / 全量 63+1 预期） | R4-04 | 测试部署 Agent | 已归档 |
| EV-0040 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-02/retest-report.md` + `screenshots/`（第二轮复测：**通过**，10 项全部已修复） | module-02 / 阶段4 | 项目负责人侧 Antigravity | **项目负责人已正式验收**（签认及结转见 EV-0044） |
| EV-0041 | 2026-12-05 | DECISION | 阶段 5 计划 V1.0 顾问审查退回记录（三项开工条件） | 阶段5 计划 | 技术战略顾问 | 已记录（已被 V1.1 修订响应） |
| EV-0042 | 2026-12-05 | DECISION | 阶段 5 V1.1 顾问复审 #2：技术方案 **有条件通过**（三条口径写入任务单；签认前不派单） | 阶段5 计划 | 技术战略顾问 | 已记录（口径见 EV-0043） |
| EV-0043 | 2026-12-05 | PROMPT | `evidence/03-agent-prompts/S5-阶段5任务单（待签认派发）.md`（5-A~5-D 任务单 + 顾问三条强制口径） | 阶段5 派单 | 主控 Agent | 已签认并执行 |
| EV-0044 | 2026-12-05 | DECISION | 项目负责人签认阶段 4 module-02；纯净 `f4c0297` 专项 21 通过、全量 63 通过/1 失败（知识库 PATCH 结转 5-B）；指定 `f4c0297` 为阶段 5 唯一开工基线 | 阶段4 验收 / 阶段5 基线 | 项目负责人 | **已签认并锁定基线** |
| EV-0045 | 2026-12-05 | GIT | Commit `4846177`（S5-B 知识库 `updated_at` refresh 回归修复 + PATCH 序列化用例，2 文件） | S5-B | 主控 Agent | 已归档 |
| EV-0046 | 2026-12-05 | GIT | Commit `21e6562`（S5-A 网关锁定：`net_guard.py` + 四路径防 SSRF + 流式状态机 8s 首正文/30s 共享，5 文件） | S5-A | 主控 Agent | 已归档 |
| EV-0047 | 2026-12-05 | GIT | Commit `f9f8922`（S5-C 对话 SSE 响应边界：流前 HTTP 包络/流后 error 帧不发 done，2 文件） | S5-C | 主控 Agent | 已归档 |
| EV-0048 | 2026-12-05 | GIT | Commit `e08d939`（S5-D 前端 AI 页终态帧优先与 error 不误显成功，1 文件） | S5-D | 主控 Agent | 已归档 |
| EV-0049 | 2026-12-05 | TEST | `evidence/08-testing-reports/阶段5_module03纯净回归报告.md`（基于纯净 e08d939：全量 **81 passed / 0 failed**、tsc 0、build 0；7 项无 Key 未验证如实清单） | S5-E | 测试部署 Agent | 已归档（真实端到端未验证） |
| EV-0050 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-03/development-summary.md`（阶段 5 四条链路开发总结） | module-03 | 主控 Agent | 已初审（不通过，3×P1；见 EV-0052） |
| EV-0051 | 2026-12-05 | GIT | Commit `54780bb`（M03-P1-01~03 修复：受控出站绑定校验 IP/首正文 8s 固定截止/显式完成标志区分 + 8 离线用例，4 文件） | S5R-A | 主控 Agent | 已归档 |
| EV-0052 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-03/initial-audit-report.md`（初审：不通过，3×P1）+ `fix-record.md`（逐条修复映射） | module-03 | WorkBuddy 审查 / 主控 Agent | 初审已归档，修复已复测通过（EV-0057） |
| EV-0053 | 2026-12-05 | PROMPT | `evidence/03-agent-prompts/S5R-module03修复任务说明.md`（M03-P1-01~03 修复规格与离线测试要求） | S5R-A | 主控 Agent | 已归档 |
| EV-0054 | 2026-12-05 | GIT | Commit `297333d`（S5F-1：聊天页区分 manual/unexpected 中断原因，2 前端文件，tsc/build 0） | S5F-1 | 主控 Agent | 已归档 |
| EV-0055 | 2026-12-05 | GIT | Commit `82da436`（S5F-2：E2E 三态取证框架 + 6 截图 + 运行手册 + 证据报告，services mock LLM） | S5F-2 | 主控 Agent | 已归档 |
| EV-0056 | 2026-12-05 | TEST | `evidence/08-testing-reports/阶段5_三态页面证据报告.md` + `evidence/07-feature-screenshots/stage5_three_states/`（Playwright 真机：ALL_STATES_DONE ok=True；state1/2/3 全绿含流式部分正文可见） | S5F-2 | 主控 Agent | 已归档（离线 mock；真实联调未验证） |
| EV-0057 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-03/retest-report.md`（独立复测：3×P1 代码+离线回归 **通过**；专项 39/39、全量 89/89；阶段 5 维持未验收，待真实联调与页面证据） | module-03 | WorkBuddy 审查 | 已归档（页面证据已由 EV-0056 补齐） |
| EV-0058 | 2026-12-05 | GIT | Commit `b352887`（阶段6 代码：19 文件 +2951/-38，零混越界：agents registry/orchestrator/admin API + 3 专业 Skill + intent/service + 前端 Agent 页） | S6-A/B/C | 主控 Agent | 已归档（v0.4） |
| EV-0059 | 2026-12-05 | GIT | Commit `115452e`（阶段6 五案例测试 test_agents_cases.py + 阶段6 自测报告） | S6-D | 主控 Agent | 已归档 |
| EV-0060 | 2026-12-05 | TEST | `evidence/08-testing-reports/阶段6_模块自测报告.md`（五案例 5/5；工作树全量 111 passed/0 failed） | S6-D | 测试部署 Agent | 已归档 |
| EV-0061 | 2026-12-05 | TEST | 纯净 `115452e` 全量复跑（`git archive` 隔离，主控实跑）：**111 passed / 0 failed，EXIT=0** | S6-D | 主控 Agent | 已归档 |
| EV-0062 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-04/development-summary.md`（阶段6 五类 Agent+管理后台开发总结） | module-04 | 主控 Agent | 待 Antigravity 独立审查 |
| EV-0063 | 2026-12-05 | REQ | `01 项目需求与PRD/07_阶段6开发计划_DiffFirst.md` + `evidence/03-agent-prompts/S6-阶段6任务说明.md`（Commit ab87536） | 阶段6 计划 | 主控 Agent | 已归档 |
| EV-0064 | 2026-12-05 | GIT | Commit `c8ec0fe`（部署底座加固：Caddyfile `root * /srv/frontend` P0 修复 / net_guard `trust_env=False` 禁代理绕过 / DB 连接池 20+20；caddy validate 通过、回归 39 passed） | 部署加固 | 主控 Agent | 已归档 |
| EV-0065 | 2026-12-05 | DEPLOY | `evidence/09-cloud-deployment/部署选型与加固记录_DeepSeek_百炼_香港.md`（DeepSeek deepseek-chat + 百炼 qwen-plus/text-embedding-v3 + 华为云香港免备案节点；上云核销清单） | 阶段8前置 | 主控 Agent | 已归档（真实端到端待 Key/上云） |
| EV-0066 | 2026-12-05 | GIT | Commit `3e17ed8`（module-04 修复：P1-01并行会话隔离/P1-02禁用降级GENERAL/P1-03顺序全失败FAILED/P2-01整任务超时/P3 前后端，6 文件 +350/-15） | R6-01/02 | 主控 Agent | 已归档 |
| EV-0067 | 2026-12-05 | CODEAUDIT | `docs/quality-audit/module-04/fix-record.md`（P1×3/P2×1/P3×4 逐条修复映射 + 真实回归） | module-04 | 主控 Agent | 修复完成待复测 |
| EV-0068 | 2026-12-05 | TEST | 纯净 `3e17ed8` 全量复跑（主控实跑）：**116 passed / 0 failed，EXIT=0**（较 111 增 5 回归用例）；专项 22 passed | R6-01 | 主控 Agent | 已归档 |
| EV-0069 | 2026-12-05 | GIT | Commit `e846014`（module-04 复测修复：M04-R2-P1-01 隐私意图注册表非空确定性拦截 + M04-R2-P2-01 运行日志独立事务，2 文件 +97/-21） | R6B-01 | 主控 Agent | 已归档 |
| EV-0070 | 2026-12-05 | TEST | 纯净 `e846014` 全量复跑（主控实跑）：**118 passed / 0 failed，EXIT=0**（较 116 增 2 回归用例）；专项 24 passed | R6B-01 | 主控 Agent | 已归档 |
| EV-0071 | 2026-12-05 | DECISION | **阶段 6（module-04）正式验收签认**（项目负责人）：轻量复测通过（M04-R2-P1-01/P2-01 修复 `e846014`）+ 技术战略顾问独立隔离复核 100% 绿灯（专项 27 passed / 全量 116 passed / tsc+vite 0）；最终基线 `e846014`（纯净全量 118/0） | 阶段6 验收 | 项目负责人 | **已签认** |
| EV-0072 | 2026-12-05 | DOC | `campus-data/语料采集与评测基准_CM-QA-002_V1.0.md`（顾问 20 份语料采集方案 + 32 题 8 题型评测集 + 分类建档防呆：需建 school_overview/colleges/service_guides） | 阶段7 基准 | 主控 Agent | 已归档 |
| EV-0073 | 2026-12-05 | REQ | `01 项目需求与PRD/08_阶段7开发计划_测试与评测_DiffFirst.md`（CM-QA-001/002 计划草案，先审后干） | 阶段7 计划 | 主控 Agent | 待项目负责人放行 |
| EV-0074 | 2026-12-05 | GIT | Commit `c7aee50`（阶段7 Q7-A 路由边界修复：Q18 多轮指代旁路 + Q30 SERVICE_GUIDE×LIFE→service+campus_life + INTENT_SYSTEM_PROMPT 七分类/agents，3 回归） | Q7-A | 主控 Agent | 已归档 |
| EV-0075 | 2026-12-05 | GIT | Commit `9d044eb`（阶段7 Q7-B Step1：test_stage7_qa.py 6 用例 + worker ARQ 验证 + 语料采集说明&扫描件负例 + E2E 三态刷新 + 计划/放行指令归档） | Q7-B | 主控 Agent | 已归档 |
| EV-0076 | 2026-12-05 | TEST | `evidence/08-testing-reports/阶段7_Step1_进展报告.md`（6 passed：10 独立账号并发零 429/5xx、单账号第7次429、403、跨用户隔离、单号并发唯一；worker 注册 process_document 连 Redis；E2E ALL_STATES_DONE ok；**语料 0/20：*.ynufe.edu.cn 沙箱与宿主出口均阻断 ECONNRESET**，如实待联网补采；扫描件负例已合成） | Q7-B | 测试部署 Agent | 已归档（语料网络受限） |
| EV-0077 | 2026-12-05 | TEST | 纯净 `9d044eb` 全量复跑（主控实跑）：**127 passed / 0 failed，EXIT=0**（118+3 Q7-A+6 Q7-B） | 阶段7 Step1 | 主控 Agent | 已归档 |
| EV-0078 | 2026-12-05 | GIT | Commit `c3346ca`（阶段7 Step2 环境就绪：seed_admin.py / seed_categories_guides.py / ingest_campus_data.py + 就绪报告；真实全栈 api+worker+web 禁 mock；7 分类 + 4 办事指南幂等） | Q7-C | 主控 Agent | 已归档 |
| EV-0079 | 2026-12-05 | TEST | `evidence/08-testing-reports/阶段7_Step2_环境就绪报告.md`（health healthy db/redis up；前端/登录/静态 200；分类 7/指南 4 均 PUBLISHED；worker ARQ 连 Redis；三容器 Up 保持；限制：无 Key 真实端到端未验证、语料未落盘 0/20） | Q7-C | 测试部署 Agent | 已归档（环境就绪，待 Key+语料） |
| EV-0080 | 2026-12-06 | LOG | 开工盘核：五容器恢悉（health healthy）；清理 4 条 E2E mock 残留 `ai_model_configs`（`http://mockllm:8790`，其中 2 条 PRIMARY 会污染真实联调）→ models=0 待真实 Key；语料 0/20；备选源 gaokao 412 / ynufe ECONNRESET（宿主出口确认受限） | 开工盘核 | 主控 Agent | 已记录 |
| EV-0081 | 2026-12-06 | DOC | `evidence/10-competition-demo/46项验收总核对表初稿.md`（38/46 已验证；5 待 Key/语料；4 待部署；2 待编写录制） | 阶段8 | 主控 Agent | 已归档 |
| EV-0082 | 2026-12-06 | DOC | `evidence/10-competition-demo/演示脚本与PPT大纲.md`（3~5 分钟分镜 + 12 页 PPT 大纲 + 素材清单） | 阶段8 | 主控 Agent | 已归档 |
| EV-0083 | 2026-12-07 | DIAG | Embedding 失败根因定位：非域名/维度问题，百炼账号 `AllocationQuota.FreeTierOnly`（中转站与官方端点均 40x）；已将 `EMBEDDING:PRIMARY` base_url 修正为官方 `dashscope.aliyuncs.com` | Step2 联调 | 主控 Agent | 已修复（额度恢复后 1024 维实测可用） |
| EV-0084 | 2026-12-07 | FIX | api 容器运行 2026-12-04 旧镜像导致 `/admin/agents`、`/agent-runs` 404（阶段6 功能实际不可用）；`docker compose build api worker` 重建后接口 200（D7-01） | Step2 联调 | 主控 Agent | 已修复 |
| EV-0085 | 2026-12-07 | DOC | T1 语料补齐：新增 5 份（学生手册 34.8MB PDF→587 切片、违纪处分条例、收费公示、后勤联系方式、安宁校区后勤指南）+ `_缺口清单.md`（7 项缺口如实记录） | Step2 语料 | 语料采集 C1 | 已归档 |
| EV-0086 | 2026-12-07 | TOOL | `scripts/sync_corpus_ledger.py` 自动生成 `campus-data/README.md` 台账（34 份，7 分类计数，幂等） | Step2 台账 | 台账同步 C2 | 已归档 |
| EV-0087 | 2026-12-07 | TOOL | `scripts/eval_32_questions.py`（CM-QA-002 32 题、8 题型号判定、JSON+MD 输出、--dry-run/--only）；Q29/Q30 改流式解析 `done.agents_involved`（C-EVAL@1 澄清） | Step2 评测 | 评测脚本 C3 | 已归档 |
| EV-0088 | 2026-12-07 | TEST | 真实入库结果：**READY 32 / FAILED 1 / 709 切片**；唯一 FAILED 为扫描件负例（D-02 通过）；学生手册 587 切片 | Step2 入库 | 主控 Agent | 已达成 |
| EV-0089 | 2026-12-07 | FIX | 本轮修复 7 项真实缺陷：D7-01 旧镜像、D7-02 文档详情 500、D7-03 reindex 500、D7-04 模型 PATCH 500、D7-05 ARQ job_id 幂等致 PENDING 卡死、D7-06 embedding 超时/worker 并发、D7-07 入库 source_url 解析；均真实接口复测 | Step2 联调 | 主控 Agent | 已修复 |
| EV-0090 | 2026-12-07 | TEST | `evidence/08-testing-reports/阶段7_全链路测试报告.md` + `阶段7_AI评测报告_32题.md`（32 题自动 28 通过/1 失败/3 待人工；专项实验：Q24 H-06 通过、Q31 E-06 通过、Q32 备用模型 403/429 未验证；Q20 GENERAL 兜底失败）；环境过渡件 `scripts/tls_bridge.py` | Step2 收口 | 主控 Agent | 未达签收（2 项阻断） |
| EV-0091 | 2026-12-08 | FIX | 第十步体验优化：`campus_life/service` 白名单扩 student_handbook；`RETRIEVAL_STRONG_SCORE=0.58` 质量门回退全库；`GuideService.list_for_ai` 入证据；`_execute_multi_agent` Master 单次汇总（统一 1..N 编号、单 H1）；子调用 CHAT_SUBAGENT 不扣次 + Master CHAT 扣 1 次；usage 聚合；PARTIAL_EVIDENCE 提示词；新增 6 条单测 | 第十步 | 主控 Agent | 已完成 |
| EV-0092 | 2026-12-08 | TEST | After 同集回归：**32 题 29 通过 / 0 失败 / 3 待人工**；行内硬拼 H1 3/3→0/3；引用统一编号；Q21 已确认 4 项+待核实；Q30 答出宿舍作息；Q32 容灾 `FAILED(UNSAFE_OUTBOUND_URL)`+`SUCCESS(is_fallback=true)` 双流水通过；H-06/Q31 复跑通过；离线 pytest **134 passed**、前端 build 0 error | 第十一步 | 主控 Agent | 已完成 |
| EV-0093 | 2026-12-11 | FIX | 审查计划 2.0 TC-01~TC-04 实施：重复语料 `_47/_48` 归档+冲号重命名（`_59/_60`）、台账 36 份序号唯一；Master 360 / 子 Agent 300 tokens；`export_guides_corpus.py` 导出 4 条指南并入知识库（READY）；`ingest_campus_data.py --verify` 只读对账 | 第十步 | 主控 Agent | 已完成 |
| EV-0094 | 2026-12-11 | TEST | Final 32 题：**29 通过 / 0 失败 / 3 待人工（专项已核销）**；中位 6.87s、max 19.9s（Q18 两轮）；Q28/Q29/Q30 12.5/14.9/11.9s 单 H1；对账 `READY=36 FAILED=1 未入库=0 同名重复=0`（37 文件/37 文档）；全量 pytest 134 passed | 第十二步 | 主控 Agent | 已完成 |
| EV-0095 | 2026-12-10 | REVIEW | 独立审查 TC-R1~R6（`4dab9b5`）后主控复核：五容器 healthy + TLS 桥通（0.33s/0.93s）；全量 pytest **137 passed**；R2 32 题 **29/0/3（有效 32/32）**；DB `36 READY / 0 FAILED`、对账全 0；阶段 5 遗留 **7/7 核销**（含 error 帧实图）；《全链路测试报告》§十三 签认提请（3 项 P3：契约 450↔800 未同步、Q07 16.5s、Q32 同源备用） | 阶段7签认 | 主控 Agent | 提请签认 |
