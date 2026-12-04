# CampusMind 部署架构与技术决策记录（S2-06 交付物 · 冻结版）

- 文档版本：V1.0（冻结）｜日期：2026-12-04｜编制：测试部署 Agent（主控审核）
- 组成：部署架构 + ADR 增量（继承 ADR-001~006、008~010；升级 ADR-007；新增 ADR-011、ADR-012）

---

## 一、生产部署架构

```text
公网 ──443──> [Caddy]（自动 HTTPS / 安全头 / SSE 无缓冲反代 / SPA 静态托管）
                 │
                 ▼
        [api 容器 FastAPI :8000]（仅回环 127.0.0.1 供调试，公网只经 Caddy）
                 │
     ┌───────────┼─────────────┐
     ▼           ▼             ▼
[postgres]   [redis]      [worker ARQ]
pgvector:pg16  redis:7    同一镜像不同命令
（internal 网络，零公网端口，AOF 持久化）
```

**Compose 服务（docker-compose.prod.yml）**：caddy / api / worker / postgres / redis；网络 `internal`（internal:true，postgres/redis 不可出网）+ `web`（caddy/api/worker；worker 需出网调用 LLM 上游）；卷 pgdata/uploads/backups/redisdata/caddy_data/caddy_config；全部 restart: unless-stopped；全服务 healthcheck；`POSTGRES_PASSWORD`/`SITE_DOMAIN` 缺失时 fail-fast。

**Caddy 要点**：`{$SITE_DOMAIN}` 环境变量注入；ACME 自动证书；HSTS/nosniff/X-Frame-Options/Referrer-Policy；`/api/v1/conversations/*/messages` 独立 handle + `flush_interval -1`（SSE 不缓冲、不压缩）；其余 /api gzip；SPA try_files 回退 index.html。

**服务器建议**：4 核 / 8GB / 100GB SSD / 5Mbps+（最低兼容 2C4G）；华为云（ECS + 安全组仅放行 443/80）。

**域名与备案（ADR-009）**：首选已备案主域名二级域名（当日可签发证书上线）；应急香港/新加坡节点 + 备案通过后备份迁移国内。

**备份恢复**：`backup.sh`（pg_dump -Fc + uploads tar + 14 天滚动清理，cron 每日 03:00）、`restore.sh`（停 api/worker → pg_restore --clean → 解包 uploads → 重启）；RPO≤24h / RTO≤30min；每季度演练恢复。

**可观测性**：JSON 结构化日志（request_id 串联）、`/api/v1/health`（db/redis 探针）、`ai_usage_logs` 成本流水、`audit_logs` 安全审计；不引入 Prometheus（首版规模，结构化日志足够）。

---

## 二、ADR 继承清单（冻结继承，详见 documentation/TECHNICAL_DECISIONS.md）

| ADR | 决策 | 状态 |
|---|---|---|
| ADR-001 | 前后端分离 + 模块化单体（非微服务） | 继承 |
| ADR-002 | Python 3.12 + FastAPI + SQLAlchemy 2.0 Async | 继承 |
| ADR-003 | PostgreSQL 16 + pgvector 一体化 | 继承 |
| ADR-004 | Redis 7 + ARQ（限流/队列/黑名单） | 继承 |
| ADR-005 | React 18 + TS + Vite + Tailwind + shadcn/ui | 继承 |
| ADR-006 | OpenAI 兼容协议 + 服务端加密密钥库 + 主备容灾 | 继承 |
| ADR-008 | 轻量逻辑多租户（tenant_id） | 继承 |
| ADR-009 | 容器化 + 未备案域名两阶段公网部署 | 继承 |
| ADR-010 | 首批模型锁定 + DeepSeek 无 Embedding 采用阿里百炼 text-embedding-v3 | 继承 |

## 三、ADR-007 升级（v2）：五类业务 Agent + Skill 注册底座 + 有限自主

- **背景**：ADR-007 v1 为"轻量意图路由 + 可插拔 Skill 接口替代重型自主 Agent"；《手册 v1.1》§10.1 要求首版至少五类业务 Agent（Master / Campus QA / Academic / Campus Life / Service）并具备注册发现、任务调度、多 Agent 协作、执行日志。
- **决策（v2）**：保留 Skill 可插拔底座，正式确立五类业务 Agent 体系；Master 负责意图识别与调度；四类专业 Agent 作为内置 Skill 实现；`agent_registry` 表驱动注册与发现；有限自主参数（max_rounds=3 / agent_timeout=20s / task_timeout=30s / max_tool_calls=3 / max_parallel=2）；执行轨迹写 `agent_run_logs`。
- **影响**：新增 2 表（ADR-011）与 Agent 管理 API；阶段 6 任务 CM-AI-005/CM-ADMIN-001/002 承接；不影响既有对话/配额/RAG 架构。
- **不改什么**：仍是模块化单体，不引入重型自主规划循环、外部 Agent 运行时或插件市场（P2 保留）。

## 四、ADR-011（新增）：Agent 系统数据模型

- **决策**：新增 `agent_registry`（注册/发现/启停用/提示词/工具白名单）与 `agent_run_logs`（执行轨迹）两表；外键 SET NULL 保日志可留存；结果摘要 ≤500 字且禁止正文落库。
- **理由**：配置驱动扩展（新增 Agent 不改调度代码）；日志可追溯支撑管理后台验收（E-09）。
- **影响**：数据库 16→18 表；迁移与种子纳入 CM-INFRA-001。

## 五、ADR-012（新增）：模块独立 AI 审查门禁

- **决策**：自阶段 3 起，每个 CM-* 模块完成后必须执行手册 V1.1 七步独立审查（CodeArts 开发→自测→Git→Antigravity 审查→修复→复测→项目负责人验收）；P0 未清零不得进入下一模块；审查记录存 `docs/quality-audit/module-NN/` 并登记 `CODEAUDIT`。
- **理由**：手册 V1.1 强制要求；防止功能表面可用、实际异常。
- **影响**：每个模块完成标准增加审查报告与复测报告；Git 提交增加"审查前/修复后"两次记录。

## 六、阶段 2 冻结声明

本文件与 `documentation/TECHNICAL_DECISIONS.md` 共同构成技术决策冻结基线。部署与选型变更须 RFC 并经项目负责人批准；ADR-007 自本文件起以 v2 为准。