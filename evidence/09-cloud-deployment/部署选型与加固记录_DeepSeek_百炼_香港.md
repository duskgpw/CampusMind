# 部署选型与生产底座加固记录（含 P0 修复）

- 日期：2026-12-05｜来源：技术战略顾问《DeepSeek+阿里百炼+华为云香港免备案部署实战手册 V1.0》+ 主控独立核实与修复
- 性质：阶段 8（部署）前置加固；**与阶段 6 功能代码分离提交**

## 一、三项核实与修复（主控独立核对，全部属实并已修复）

| 编号 | 问题 | 核实结论 | 修复 |
|---|---|---|---|
| **P0** | `deploy/Caddyfile` 缺 `root`，公网首页/静态资源 100% 404 | ✅ 属实：`handle {}` 仅 `encode gzip`+`try_files`+`file_server`，无 root；`docker-compose.prod.yml:112` 挂载 `./frontend/dist:/srv/frontend:ro` | ✅ 在 handle 块加 `root * /srv/frontend`；`caddy validate` → **Valid configuration** |
| P1 | `net_guard.build_safe_client` 未禁环境代理，可经代理绕过 SSRF 目标绑定 | ✅ 属实：`httpx.AsyncClient(follow_redirects=False, transport=...)` 默认 `trust_env=True` 会读取 HTTP(S)_PROXY/ALL_PROXY | ✅ 加 `trust_env=False`；四路径测试回归 39 passed |
| P1 | `core/database.py` 连接池默认 5+10，25 路并发 SSE 易耗尽 | ✅ 属实：`create_async_engine(url, pool_pre_ping=True)` 无池参数 | ✅ `pool_size=20, max_overflow=20, pool_timeout=30` |

- 提交：见修复 Commit（`fix: 部署底座加固...`）；验证：compileall OK / Caddy valid / pytest 网关+对话 39 passed。

## 二、真实模型与部署选型（冻结架构 ADR-009/010 兼容）

| 用途 | 供应商/地址 | 模型 | 说明 |
|---|---|---|---|
| 主对话 CHAT / PRIMARY | `https://api.deepseek.com` | `deepseek-chat` | ⚠️ 勿用 `deepseek-reasoner`（思考阶段无 content 输出 → 触发 8s 首字熔断） |
| 备用对话 CHAT / BACKUP | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` | 复用百炼 Key，实现异构双活容灾 |
| 向量 EMBEDDING / PRIMARY | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `text-embedding-v3` | 代码已内置 `dimensions=1024`、`batch_size=10`，与百炼原生匹配 |

- 部署节点：**华为云亚太-中国香港（4C8G，Ubuntu 22.04/24.04）+ 按流量计费 10~20Mbps**，免 ICP 备案（ADR-009 应急方案）。
- 域名：A 记录直指香港公网 IP；如用 Cloudflare 必须 **DNS Only（灰云）**，否则 SSE 被缓冲且 Caddy ACME 证书签发受阻。
- 生产编排：`docker-compose.prod.yml`（caddy/api/worker/postgres/redis；db/redis internal 网络零端口；worker 入 web 出网）。
- 密钥注入：全部经 `.env`/管理端录入（AES 落库），**不在聊天中发送密钥**。

## 三、上云 30 分钟核销清单（供阶段 8 执行）

1. `cp .env.example .env` 填 `SITE_DOMAIN`/`POSTGRES_PASSWORD`/`JWT_SECRET`/`APP_MASTER_KEY`；
2. `docker compose -f docker-compose.prod.yml up -d`；`alembic upgrade head` + `python -m app.cli init-system`；
3. 管理端录入 3 个模型配置（上表）→ 连通测试通过；
4. 上传 1 份公开语料 → 入库 → 提问 → 流式回答带引用；
5. 公网 HTTPS 访问首页（验证 P0 修复：静态资源 200）、注册登录、AI 对话、Agent 管理页；
6. 备份 `backup.sh` 演练 + `restore.sh` 验证。

## 四、未验证项（如实）

- 真实 DeepSeek/百炼 Key 端到端（待负责人配置）；真实 HTTPS 握手与香港节点公网连通（待上云）。
- 三项修复已通过本地静态/配置/回归验证，真实公网效果待阶段 8 部署确认。