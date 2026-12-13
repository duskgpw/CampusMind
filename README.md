# CampusMind · 云南财经大学校园综合 AI 服务平台

面向高校师生的一站式校园 AI 入口：**有据可查的校园问答 + 可落地的办事闭环 + 有记忆的个人工作台**。

- 前端：React 18 + TypeScript + Vite + TailwindCSS + Radix/shadcn
- 后端：FastAPI + SQLAlchemy 2.0 (async) + PostgreSQL/pgvector + Redis + ARQ
- AI：OpenAI 兼容网关（主备容灾）+ DeepSeek CHAT + 阿里云百炼 Embedding（1024 维）+ 自研 RAG 与多 Agent 编排
- 质量基线：`pytest` **334 passed / 0 failed**、`tsc --noEmit` 与 `vite build` **0 error**、`ruff` 77（基线不新增）

## ✨ 核心能力

| 领域 | 能力 |
| --- | --- |
| AI 问答（RAG） | 意图七分类、分类优先 + 质量门回退检索、`<untrusted_campus_docs>` 防注入沙箱、【资料N】引用与来源卡片、拒答净化（无依据不推无关引用） |
| 多 Agent | Master 调度（SINGLE / SEQUENTIAL / PARALLEL）、串行 `prior_outputs` 注入、单次流式汇总（统一编号、单一 H1）、子调用不重复计费 |
| 校园知识库 | 上传→解析（PDF/Word，扫描件拦截、OOXML 与 ZIP 炸弹防护）→切片→向量化→检索；过期（EXPIRED）文档零命中 |
| 个人工作台 | 档案（注册自动建档）、偏好/记忆（过期过滤）、任务（草案→确认→执行）、日程（枚举归一）、个人知识库（200MB 配额） |
| 办事闭环 | 报修（楼栋/房间自动补全）、班级通知（送达人数）、奖学金（资格评估）、学习计划——全部「草稿→确认→落库」 |
| 管理与治理 | 用户/RBAC、知识库与切片预览、Agent 管理（自定义 Agent 改提示词即时生效、`/test` 真探测）、模型与配额、审计日志 |
| 安全 | 租户隔离、JWT+会话吊销、可信代理解析与账号级登录限流、密钥 AES 加密与日志脱敏、SSRF 防护、上传 magic bytes 校验 |

## 🚀 快速开始（本地）

```bash
# 1) 准备环境变量（复制模板后填写密钥）
cp .env.example .env

# 2) 启动全套（PG + Redis + API + Worker）
docker compose up -d

# 3) 数据库迁移与演示数据
docker exec campusmind-api alembic upgrade head
docker exec campusmind-api python -m app.cli seed-v11-demo

# 4) 前端
cd frontend && npm ci && npm run dev
```

访问 `http://localhost:5173`，API 文档 `http://localhost:8000/docs`。

> 演示账号：`student1@ynufe.edu.cn` / `teacher1@ynufe.edu.cn` / `admin@ynufe.edu.cn`
> 演示密码由本地 `.env`（`V11_DEMO_PASSWORD` / `INITIAL_ADMIN_PASSWORD`）决定，仓库不保存任何真实密钥。
>
> 若容器出站 TLS 被本地网络策略阻断（表现为调用模型超时），可在宿主机运行 `python scripts/tls_bridge.py`（SNI 透传，仅本地联调用途）。

## 🧪 测试与质量

```bash
# 后端（使用独立测试库 campusmind_test）
docker exec -e TEST_DATABASE_URL="postgresql+asyncpg://campusmind:campusmind@campusmind-postgres:5432/campusmind_test" \
  -e TEST_REDIS_URL="redis://campusmind-redis:6379/15" \
  campusmind-api python -m pytest tests -q

# 前端
cd frontend && npx tsc --noEmit && npm run build
```

CI 见 `.github/workflows/ci.yml`（PostgreSQL 使用 `pgvector/pgvector:pg16` 镜像）。

## 📁 目录结构

```
backend/         FastAPI 应用（13 业务模块：auth/users/chat/knowledge/notices/guides/tickets/personal/campus_sim/ai_gateway/quotas/audit/tenants）
frontend/        React SPA（workspace 师生端 + admin 管理端）
campus-data/     校园语料（36 份台账 + 采集脚本说明）
deploy/          Caddyfile 与备份/恢复脚本
evidence/        验收证据（测试报告、截图、评测数据）
scripts/         采集/入库/评测/对账/联调脚本
docs/            架构、数据库、API、部署文档
```

## 🔐 安全说明

- 仓库**不包含** `.env`、真实 API Key、证书私钥；`git history` 已核查无密钥泄露。
- 生产部署请设置强 `JWT_SECRET` / `APP_MASTER_KEY`，并关闭演示重置（`ENABLE_DEMO_RESET=false`，prod 恒不挂载）。
- 详见 `docs/DEPLOYMENT.md` 与 `deploy/`。

## 📊 评测基线

- CM-QA-002 32 题：**29/32 自动通过（90.6%）**，Q24（过期拦截）/Q31（禁用降级）/Q32（主备容灾）专项通过 → 有效 32/32
- 时延：中位 6.3s；多 Agent 12.5–15s
- 知识库：36 文档 READY / 709+ 切片

## 🗺️ 路线

多校 SaaS → 校内系统（教务/一卡通）真实对接 → Agent 生态与工具市场 → 成本与质量看板。

## 📄 License

比赛与教学用途；第三方依赖遵循各自许可证。