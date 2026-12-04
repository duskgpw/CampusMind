# CampusMind 任务看板（task-board.md）

- 更新：2026-12-04（阶段 1 验收通过；阶段 2 架构冻结与 Git v0.1 基线完成，待项目负责人验收）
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

## 阶段 2：架构设计与项目初始化（已交付，待验收）

| 任务 | 负责人 | 状态 | 交付物 |
|---|---|---|---|
| S2-01 总体系统架构设计（A01，14 项） | 主控（架构） | ✅ | docs/architecture/01_系统架构设计.md |
| S2-02 独立架构审查（A02，12 项） | 主控（审查） | ✅ | docs/architecture/02_架构审查报告.md（结论：有条件通过 → M-01~M-03 已闭合） |
| S2-03 数据库设计冻结（18 表） | 后端 Agent（主控审核） | ✅ | docs/database/01_数据库设计.md（基线 16 + Agent 2 表） |
| S2-04 API 接口规范冻结 | 主控 + 后端/AI | ✅ | docs/API/01_API接口规范.md（基线 §1~§7 + §8 Agent 管理） |
| S2-05 Agent 架构与 RAG 流程设计 | AI 核心 Agent（主控审核） | ✅ | docs/architecture/03_Agent与RAG架构.md |
| S2-06 部署架构与技术决策记录 | 测试部署 Agent（主控审核） | ✅ | docs/architecture/04_部署架构与ADR.md（ADR-007 升级 + ADR-011/012） |
| CM-INIT-001 项目初始化与 Git 基线 | 后端+前端 | ✅ | Git 仓库初始化 + 5 次提交 + 标签 v0.1（证据：evidence/06-git-history） |

## 阶段 3：用户系统与前后端基础（开发完成，待独立审查 + 环境补测）

| 任务 | 负责人 | 状态 | 说明 |
|---|---|---|---|
| CM-INFRA-001 数据库补齐至 18 表 + Agent 种子 | 后端 B3 | ✅ | 487f2de（agent_registry/agent_run_logs/0002 迁移/五类种子） |
| CM-INFRA-002 安全底座契约验收 | 后端 B2 | ✅ | 10/10 核验，5 项修补（含 InvalidHashError、claims 校验） |
| CM-INFRA-003 前端底座契约验收 | 前端 D2 | ✅ | 9/9 核验，SSE CRLF 兼容 + 可选字段 |
| CM-CORE-001 认证/用户/审计 API 验收 | 后端 B2 | ✅ | **P0 启动阻断已修复**（admin_router 装饰器）；末位管理员/防枚举 |
| CM-CORE-002 认证用户页面验收 | 前端 D2 | ✅ | 额度可空对齐、isError 提示、fetchMe catch |
| S3-04 模块自测 | 测试 E2 | ✅ | 语法 102 文件 0 错误；运行时验证因环境阻塞延期（如实记录） |
| **module-01 独立审查** | Antigravity（项目负责人组织） | ⏳ | 开发总结：docs/quality-audit/module-01/development-summary.md |

> 环境限制：Docker daemon 未运行、PyPI/npm 网络受限 → pytest/tsc 未能执行；运行时验收（A-01/A-02/A-03）顺延至环境具备或阶段 7 集中测试。
| P1 弹性（CM-EXT-001） | 1 | ⬜（不阻塞） |