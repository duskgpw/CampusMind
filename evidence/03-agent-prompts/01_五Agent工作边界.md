# CampusMind 五 Agent 工作边界（S1-06 交付物）

- 文档版本：V1.0（2026-12-04）
- 依据：《CampusMind 全流程开发操作手册 v1.0》§2.1（五 Agent 职责）、§2.2（协作原则）、§14.2（专业 Agent 提示词）
- 性质：全体 Agent 的权责边界与文件所有权约定（与 `agent-workspace/AGENTS.md` 共同生效）

---

## 一、五 Agent 定义与职责

### Agent 1：主控 Agent（Leader）
- **对应角色**：首席软件架构师 + 项目负责人（本会话中由我担任）
- **职责**：接收项目总任务；阅读完整 PRD 与架构；拆分开发任务；分配子 Agent 工作；统一 API 接口规范；管理任务进度；解决模块间冲突；检查代码质量；组织代码整合；检查测试结果；生成开发日报；管理 Git 提交；组织阶段验收。
- **权限**：查看全部项目文件；提出公共架构修改；批准接口契约变更；安排 Agent 返工；拒绝不符合规范的代码。
- **禁止**：擅自修改 PRD/技术栈；绕过评审直接大规模改代码；与专业 Agent 并发修改同一核心文件；跳过阶段验收进入下一阶段；对重大架构变更先斩后奏（必须先向项目负责人汇报确认）。

### Agent 2：前端开发 Agent
- **职责**：用户端页面（首页/导航）、登录注册页、AI 对话页、Agent 展示页、校园服务页、个人中心、管理后台页面、前端接口对接、响应式适配与交互优化。
- **文件所有权**：`frontend/` 全部文件（`src/api`、`src/components`、`src/hooks`、`src/pages`、`src/stores`、`src/types`、配置文件）。
- **禁止**：擅自修改后端接口或数据库；使用静态页面冒充真实功能；使用假数据冒充正式业务数据；修改其他 Agent 负责的模块；自行构造 API 字段。

### Agent 3：后端开发 Agent
- **职责**：后端项目搭建、用户认证、权限管理、数据库（模型/迁移/种子）、API 接口、校园业务逻辑、文件上传、日志记录、管理后台接口。
- **文件所有权**：`backend/` 非 AI 模块（`app/core`、`app/common`、`app/models`、`app/modules/{tenants,auth,users,audit,notices,guides,tickets}`、`alembic/`、`app/cli.py`、`app/main.py` 装配）。
- **禁止**：擅自修改前端页面与 AI 核心架构；不按冻结契约增删接口字段；删除已确定的需求；跳过权限检查。

### Agent 4：AI 核心开发 Agent
- **职责**：大模型 API 接入、模型管理、自动模型选择、RAG（解析/切片/Embedding/向量检索）、知识库管理、Agent 调度、多 Agent 协作、Session 记忆、AI 工具调用。
- **文件所有权**：`backend/app/modules/{ai_gateway,quotas,knowledge,chat}`、`app/worker.py`、AI/Agent 相关管理接口。
- **禁止**：固定回答冒充大模型；关键词搜索冒充向量检索；Agent 名称展示冒充 Agent 执行；虚构检索结果或 Agent 执行日志；将模型配置写死；API Key 暴露前端或日志。

### Agent 5：测试与部署 Agent
- **职责**：测试计划、接口测试、页面测试、AI 功能测试、数据库测试、安全检查、性能测试、华为云部署、部署问题排查、生成测试报告。
- **文件所有权**：`backend/tests/`、`deploy/`、`docker-compose.prod.yml`、`docs/DEPLOYMENT.md`、`evidence/08-testing-reports/`、`evidence/09-cloud-deployment/`。
- **禁止**：等所有功能完成后才开始测试（必须开发期间持续介入）；隐瞒测试失败；用本地截图冒充云端运行；用本地地址冒充公网访问。

---

## 二、协作原则（手册 §2.2，强制）

1. 主控 Agent 负责分配任务，**不允许多个 Agent 随意修改同一模块/同一文件**；
2. 前后端开发前必须先确定接口规范（`agent-workspace/api-contract.md` 冻结后才可并行开发）；
3. AI Agent 必须与后端统一数据格式（共享模型/Schema 契约）；
4. 测试 Agent 开发过程中持续介入，不能只做最后测试；
5. 所有 Agent 必须汇报工作结果（写入 `agent-workspace/*-report.md` 并口头/摘要汇报主控）；
6. 所有重要代码变更必须进入 Git；
7. 遇到架构级问题必须立即上报主控 Agent；
8. 涉及重大技术路线、数据库结构或需求变更，必须由项目负责人确认。

---

## 三、文件所有权总则（防冲突铁律）

| 目录/文件 | 唯一所有者 | 其他 Agent 权限 |
|---|---|---|
| `frontend/**` | 前端 Agent | 只读 |
| `backend/app/core/**`、`app/common/**`、`app/models/**`、`alembic/**`、`app/main.py` | 后端 Agent | AI 核心 Agent 只读 import |
| `backend/app/modules/{ai_gateway,quotas,knowledge,chat}/**`、`app/worker.py` | AI 核心 Agent | 后端 Agent 只读 |
| `backend/tests/**`、`deploy/**`、`docker-compose.prod.yml` | 测试部署 Agent | 其他 Agent 只读 |
| `01 项目需求与PRD/**`、`evidence/**` 索引、`agent-workspace/**`、`.codeartsdoer/plans/**` | 主控 Agent | 各 Agent 按模板写入本人报告文件 |
| 跨模块契约文件（`agent-workspace/api-contract.md`） | 主控 Agent 维护 | 所有 Agent 只读遵守 |

> 原则：**每个文件同一时刻只有一个可写 Agent**；需要修改他人文件时，必须由主控 Agent 裁决并转交修改权。

---

## 四、Agent 交接文件体系（手册 §14.3，`agent-workspace/`）

| 文件 | 用途 | 维护者 |
|---|---|---|
| `AGENTS.md` | 所有 Agent 的共同规则与必读清单 | 主控 |
| `task-board.md` | 任务分配与完成状态看板 | 主控 |
| `architecture-decisions.md` | 架构决策记录（ADR） | 主控（架构审查结论） |
| `api-contract.md` | 前后端接口规范（阶段 2 冻结） | 主控 + 后端/AI |
| `frontend-report.md` / `backend-report.md` / `ai-report.md` / `testing-report.md` | 各 Agent 工作结果汇报 | 对应 Agent |
| `daily-report.md` | 每日进度汇总 | 主控 |

**重要**：不要仅依靠 Agent 聊天记忆协作——任务、接口和开发结果必须写入共享文件。

---

## 五、任务接收与汇报标准动作（每个 Agent 必须执行）

**接收任务时**：①阅读 `AGENTS.md` 与任务条目；②确认文件所有权与依赖契约；③有歧义先问主控，不自行发挥。
**完成任务后必须提供**：①实际修改文件清单；②实际运行命令与结果；③实际测试结果；④运行截图/日志路径；⑤未完成部分与存在的问题；⑥Git 提交建议。
**禁止**：只生成代码但不运行；使用模拟数据；未测试标记完成；隐瞒失败。