# 阶段 7 全链路测试与 AI 评测开发计划（CM-QA-001 / CM-QA-002）Diff-First

- 版本：V1.0（2026-12-05）｜编制：主控 Agent｜性质：阶段 7 执行计划（先审后干，需项目负责人放行）
- 前置状态：阶段 1-4 已验收；阶段 5/6 代码完成且 module-03/04 审查修复闭环，**阶段 6 待项目负责人正式验收**（本轮已建议签认）；真实模型/Embedding 端到端待负责人配 Key
- 依据：手册 §11（第三阶段测试要求）、`04_需求验收标准.md`（D/E/G 组）、`campus-data/语料采集与评测基准_CM-QA-002_V1.0.md`（顾问 32 题基准 + 20 份语料方案）

## 一、范围

| 任务 | 内容 | 交付物 |
|---|---|---|
| **CM-QA-001** | 全链路集成测试：功能/接口/数据库/AI/RAG/Agent/权限/并发（5~10 用户） | `evidence/08-testing-reports/阶段7_全链路测试报告.md` |
| **CM-QA-002** | AI 质量评测：按 32 题基准（8 题型）逐题记录期望路由/引用/实际输出/耗时；语料入库（20 份，含四格式 + 扫描件负例） | `evidence/08-testing-reports/阶段7_AI评测报告_32题.md` |

## 二、关键前置（依赖与防呆）

1. **真实 Key**（阶段 5/6 共同遗留）：DeepSeek `deepseek-chat`（主）+ 百炼 `qwen-plus`（备）+ `text-embedding-v3`（1024 维）——由项目负责人录入管理端；无 Key 时评测标「未验证」，不以 mock 代替验收。
2. **分类建档防呆**：`init-system` 仅建 4 类（academic_affairs/student_handbook/aid_policy/life_service）；上传其余文档前须在管理后台新建 `school_overview`/`colleges`/`service_guides`（**复数**，与 `ServiceSkill.knowledge_categories` 一致，零改代码命中）。
3. **语料采集**：按 `campus-data/语料采集与评测基准_CM-QA-002_V1.0.md` §二（14 md + 3 pdf + 2 docx + 1 txt + 1 扫描件负例），仅公开资料，登记 publisher/source_url。

## 三、测试用例来源

- 后端自动化：现有 `pytest tests/`（118 passed）作为回归基线；
- AI 评测：顾问 32 题（8 题型）逐题执行，记录 `meta.agents`/`citations`/`done.agents_involved`/耗时；
- 浏览器 E2E：复用 `scripts/e2e_*`（Playwright 取证框架），覆盖登录→对话→引用→Agent 协作→后台管理；
- 安全：越权（会话/工单/RAG）、防注入（Q27）、隐私拦截（Q25/Q26）、配额（Q09/超额）。

## 四、验收标准（阶段 7）

1. 32 题评测全部执行并记录（真实 Key 场景通过率目标 ≥90%；无 Key 项如实标未验证）；
2. 全链路测试报告：功能/接口/AI/RAG/Agent/权限/并发（5~10 用户）无阻断缺陷；
3. 纯净 Commit 全量回归 0 失败；
4. 测试报告与证据归档（`evidence/08-testing-reports/`），交项目负责人评审。

## 五、门禁与风险

- 阶段 7 为质量验收阶段，产出测试报告而非新功能模块；不新增代码，仅修复阻断问题；
- 风险：无 Key → 评测无法真实闭环（须负责人提供）；12-17 演示冻结（阶段 7/8 需并行压缩）。