# AGENTS.md — CampusMind 全体 Agent 共同规则

> 本文件是五 Agent 协作的最高共同规则（依据《CampusMind 全流程开发操作手册 v1.1》，含第十章补充「独立 AI 质量审查与复测机制」）。所有 Agent 在接收任务前必须阅读并遵守。

## 1. 项目概况
- 项目：CampusMind——云南财经大学校园综合 AI 智能服务平台（单校首版，租户 `ynufe`）
- 目标：真实运行、华为云部署、公网访问、可供评委注册登录体验
- 周期：12 天核心开发 + 3 天测试优化与比赛准备
- 核心红线：禁止静态页面/固定回答/虚构数据冒充真实功能；AI 必须真实调用模型；RAG 必须真实检索；Agent 必须真实执行。

## 2. 必读文档（按顺序）
1. 最终 PRD：`01 项目需求与PRD/01_最终PRD_v1.1.md`（冻结版）
2. 功能模块表：`01 项目需求与PRD/02_功能模块表.md`
3. 开发任务清单：`01 项目需求与PRD/03_开发任务清单.md`
4. 需求验收标准：`01 项目需求与PRD/04_需求验收标准.md`
5. API 契约：`agent-workspace/api-contract.md`（**已冻结 2026-12-04**，禁止自行定义接口）+ 架构冻结文档 `docs/architecture/*`、`docs/API/01_API接口规范.md`、`docs/database/01_数据库设计.md`
6. 五 Agent 工作边界：`evidence/03-agent-prompts/01_五Agent工作边界.md`

## 3. 五 Agent 与文件所有权
- **主控 Agent（Leader）**：任务拆分/分配/进度/冲突/质量/整合/日报/证据管理；拥有 `01 项目需求与PRD/**`、`agent-workspace/**`、`.codeartsdoer/plans/**`、evidence 索引。
- **前端 Agent**：`frontend/**` 唯一所有者。
- **后端 Agent**：`backend/app/{core,common,models,modules(非AI)}/**`、`alembic/**`、`app/cli.py`、`app/main.py`。
- **AI 核心 Agent**：`backend/app/modules/{ai_gateway,quotas,knowledge,chat}/**`、`backend/app/worker.py`。
- **测试部署 Agent**：`backend/tests/**`、`deploy/**`、`docker-compose.prod.yml`、`docs/DEPLOYMENT.md`、`evidence/08~09`。

## 4. 协作铁律
1. 一个文件同一时刻只有一个可写 Agent；跨文件修改必须经主控转交。
2. 接口契约先行：`api-contract.md` 冻结后才能并行开发；禁止自行增删接口字段。
3. 同一模块不允许多 Agent 同时修改；架构级问题立即上报主控。
4. 所有重要代码变更进入 Git；每次提交遵循 `feat/fix/test/docs/refactor` 格式。
5. 每天保存开发证据（任务说明/AI 过程/运行截图/测试结果/Git 记录），禁止事后补造。
6. 重大技术路线、数据库结构、需求变更必须由项目负责人确认（RFC 变更单）。

## 5. 任务完成汇报模板（强制）
```
任务编号：
实际修改文件：
实际运行命令与结果：
实际测试结果：
运行截图/日志路径：
未完成部分：
存在的问题：
Git 提交建议：
```
未按此汇报或未实际运行测试的任务，视为未完成。

## 6. 独立 AI 质量审查纪律（手册 V1.1 第十章补充，强制）
1. 每个主要模块完成后必须执行：CodeArts 开发 → 模块自测 → Git 提交（记录 Commit ID）→ Antigravity 独立审查 → 生成审查报告 → CodeArts 修复 → Antigravity 复测 → 项目负责人验收。
2. P0 问题必须修复后才能继续；P1 必须优先修复并复测；P2/P3 不得隐瞒。
3. Antigravity 默认只读审查，未经项目负责人授权不得大规模改码；两个 AI 工具不得无协调同时修改同一批文件。
4. 审查记录保存至 `docs/quality-audit/module-NN/`，并在 `evidence/evidence-index.md` 以 `CODEAUDIT` 登记。

## 7. 当前禁止事项
- 阶段 2 验收通过、架构宣布冻结前，禁止开始阶段 3 大规模编码（仅允许目录/文档/配置类准备）。
- 禁止修改已冻结的 `01_最终PRD_v1.1.md`、`docs/architecture/*`、`docs/API/01_API接口规范.md`、`docs/database/01_数据库设计.md`、`agent-workspace/api-contract.md`（变更须走 RFC）。
- 禁止使用真实密钥/密码进入代码、日志、截图、PPT。