# CampusMind 生产部署手册

对应需求 R10；容器服务约定见 `design.md` C-DOCKER@1，环境变量契约见 C-ENV-CONFIG@1，运维 CLI 见 C-CLI@1。

## 1. 部署拓扑

`docker-compose.prod.yml` 共 5 个服务、2 个网络：

| 服务 | 镜像/构建 | 网络 | 说明 |
|---|---|---|---|
| caddy | `caddy:2-alpine` | web | 终结 HTTPS、安全响应头、SSE 无缓冲反代、托管 `frontend/dist` |
| api | `./backend` 构建 | web + internal | `uvicorn app.main:app`；健康探针 `GET /api/v1/health` |
| worker | 同 api 镜像 | web + internal | `python -m app.worker`（ARQ）；需出网调用 LLM/Embedding 上游 |
| postgres | `pgvector/pgvector:pg16` | 仅 internal | 数据卷 `pgdata`；备份产物可写入 `backups` 卷（`/backups`） |
| redis | `redis:7-alpine`（AOF 开启） | 仅 internal | 数据卷 `redisdata`；SSE 队列/黑名单/限流计数 |

隔离要点：postgres/redis 仅接入 `internal` 网络（`internal: true`，不可出网）且不映射任何端口，外部无法直接触达；api 仅绑定宿主回环 `127.0.0.1:8000`（供 nginx 备选方案与排障使用），公网入口唯一经由 caddy 的 80/443。

数据卷：`pgdata`（数据库）、`uploads`（上传文件，api/worker 共享挂载 `/storage/uploads`）、`backups`（备份产物）、`redisdata`、`caddy_data`/`caddy_config`（TLS 证书与配置）。

## 2. 前置条件

- Linux 服务器（x86_64/ARM64），已安装 Docker Engine 24+ 与 compose v2 插件（`docker compose version` 可用）。
- 域名一条 A/AAAA 记录指向服务器公网 IP；防火墙/安全组放行 **TCP 80、TCP 443、UDP 443**（UDP 443 为 HTTP/3，可不放行但不影响功能）。
- 一台可运行 Node 20+ 的机器用于构建前端（本机或 CI；服务器上无需 Node）。

## 3. 环境变量全表（.env）

`cp .env.example .env` 后填写。**表 = C-ENV-CONFIG@1 全部字段 + POSTGRES_* + VITE_API_BASE_URL，外加部署脚本使用的 SITE_DOMAIN。**

### 3.1 应用

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `APP_NAME` | 否 | `CampusMind` | 应用名 |
| `ENV` | 生产必填 | `dev` | 生产固定 `prod` |
| `DEFAULT_TENANT_CODE` | 否 | `ynufe` | 默认租户编码（init-system 据此建租户） |
| `JWT_SECRET` | **是** | — | JWT 签名密钥；缺失则应用启动即失败。生成：`python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `JWT_ALGORITHM` | 否 | `HS256` | JWT 算法 |
| `ACCESS_TOKEN_EXPIRE_HOURS` | 否 | `24` | 访问令牌有效期（小时） |

### 3.2 PostgreSQL

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `DATABASE_URL` | **是** | — | SQLAlchemy 异步连接串，主机名为 compose 服务名 `postgres`。**密码必须与 `POSTGRES_PASSWORD` 一致**，示例：`postgresql+asyncpg://campusmind:<强密码>@postgres:5432/campusmind` |
| `POSTGRES_USER` | 否 | `campusmind` | postgres 容器初始用户 |
| `POSTGRES_PASSWORD` | **是** | — | postgres 容器初始密码；未设置则 compose 拒绝启动。生成：`openssl rand -base64 24` |
| `POSTGRES_DB` | 否 | `campusmind` | 初始库名 |

### 3.3 Redis

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `REDIS_URL` | 否 | `redis://redis:6379/0` | 主机名为 compose 服务名 `redis` |

### 3.4 AI 网关与检索

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `APP_MASTER_KEY` | **是** | — | AES-256-GCM 主密钥，base64 解码后必须为 32 字节，否则启动即失败；用于加密落库的模型 api_key。生成：`openssl rand -base64 32` |
| `EMBEDDING_DIM` | 否 | `1024` | 向量维度（锁定阿里云 text-embedding-v3） |
| `EMBEDDING_BATCH_SIZE` | 否 | `10` | 向量化分批大小 |
| `RETRIEVAL_TOP_K` | 否 | `6` | 检索条数 |
| `RETRIEVAL_MIN_SCORE` | 否 | `0.45` | 相似度阈值，低于则剔除 |

### 3.5 文件上传

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `UPLOAD_DIR` | 否 | `/storage/uploads` | 上传目录（容器内路径，已挂载 `uploads` 卷） |
| `MAX_UPLOAD_MB` | 否 | `20` | 上传大小上限 |

### 3.6 首个管理员与前端

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `INITIAL_ADMIN_EMAIL` | 否 | 空 | 设置后 `init-system` 受控创建首个 ADMIN；留空跳过 |
| `INITIAL_ADMIN_PASSWORD` | 否 | 空 | 同上；首登后应立即改密 |
| `VITE_API_BASE_URL` | 否 | 空串 `""` | 前端 API 基址；请求路径已自带 `/api/v1` 前缀，同源部署保持留空即可 |
| `SITE_DOMAIN` | **是**（本手册部署） | — | 反代站点域名，注入 `deploy/Caddyfile` 占位符；本地测试可设 `localhost` |

## 4. 首次部署步骤（Caddy 方案）

```bash
# 1) 获取代码并配置环境
cd /opt/campusmind
cp .env.example .env && vi .env      # 逐项核对第 3 节表格，ENV=prod、强密钥、SITE_DOMAIN

# 2) 构建前端（在本机或 CI 上执行后，将产物同步到服务器 frontend/dist）
cd frontend && npm ci && npm run build   # 产物：frontend/dist

# 3) 启动全部服务（首次会自动构建 api/worker 镜像）
cd /opt/campusmind
docker compose -f docker-compose.prod.yml up -d

# 4) 等待健康（全部服务应显示 healthy）
docker compose -f docker-compose.prod.yml ps

# 5) 执行数据库迁移（全新库一次通过）
docker compose -f docker-compose.prod.yml exec api alembic upgrade head

# 6) 初始化系统（幂等：默认租户 ynufe、配额策略 STUDENT=30/日 TEACHER=100/日 限流6/分、
#    4 个默认知识分类；若 .env 配置了 INITIAL_ADMIN_EMAIL/PASSWORD 则同时创建首个管理员）
docker compose -f docker-compose.prod.yml exec api python -m app.cli init-system

# 7) 验证
curl -fsS https://<你的域名>/api/v1/health
# 期望响应包含 {"status":"ok","db":...,"redis":...}
```

备选：未配置 `INITIAL_ADMIN_EMAIL` 时，交互式创建管理员：

```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli create-admin
```

首次注册/登录后，请在 `.env` 中清空 `INITIAL_ADMIN_PASSWORD` 并重启 api，避免临时密码留存于配置文件。

## 5. HTTPS 与域名

- **Caddy（默认方案）**：`SITE_DOMAIN` 为公网域名时，Caddy 自动向 Let's Encrypt 签发并每约 60 天自动续期，证书存于 `caddy_data` 卷；80 端口自动重定向 HTTPS。前提：DNS 已生效且 80/443 可达。`SITE_DOMAIN=localhost` 时使用内部自签 CA（仅供本地验证，浏览器会告警）。
- **nginx（备选）**：使用 `deploy/nginx.conf.example`——api 保持 `127.0.0.1:8000:8000` 映射，前端产物放置 `/var/www/campusmind`，按文件头注释用 certbot 签发证书。该方案下可停用 caddy：`docker compose -f docker-compose.prod.yml stop caddy`。
- 两个方案均含：HSTS、`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy`，并对 `/api/v1/conversations/*/messages` 关闭缓冲（Caddy `flush_interval -1`；nginx `proxy_buffering off`）以保证 SSE 逐帧直推。

## 6. 备份（deploy/scripts/backup.sh）

产物（默认写入仓库根 `backups/`，可用 `BACKUP_DIR` 覆盖）：

- `db_<时间戳>.dump`：`pg_dump -Fc` 定制格式全量备份；
- `uploads_<时间戳>.tar.gz`：`uploads` 卷内容归档（知识库源文件等）；
- 自动清理 14 天前的两类备份（`RETENTION_DAYS` 可覆盖）。

手动执行：

```bash
./deploy/scripts/backup.sh
```

每日定时（crontab -e）：

```cron
0 3 * * * cd /opt/campusmind && ./deploy/scripts/backup.sh >> ./backups/backup.log 2>&1
```

建议将 `backups/` 同步至异地/对象存储（rsync、OSS/S3 CLI 均可），本机备份不构成容灾。

## 7. 恢复与演练（deploy/scripts/restore.sh）

恢复为覆盖式操作：脚本自动停 api/worker → `pg_restore --clean --if-exists` 重建数据库对象 → （可选参数）清空并解包 uploads 卷 → 重启服务。

**演练步骤（建议每季度一次，在测试环境执行）：**

```bash
# 1) 用备份产物在测试环境执行恢复（交互输入 YES 确认；CI 中可 FORCE=1 跳过确认）
./deploy/scripts/restore.sh backups/db_20260101_030000.dump backups/uploads_20260101_030000.tar.gz

# 2) 验证
docker compose -f docker-compose.prod.yml ps                  # 全部 healthy
curl -fsS https://<域名>/api/v1/health                        # db/redis 均 ok
# 以管理员登录 → 抽查通知/知识库列表可读、知识库文档详情切片预览正常（uploads 已恢复）
# 提交一条服务请求 → 生成新单号正常（序列 Redis 数据不在 DB 备份内，属预期）

# 3) 记录演练耗时与问题，修正后归档演练报告
```

注意事项：

- Redis 数据（限流计数、会话黑名单、当日配额计数、ARQ 待处理任务）不随 pg_dump 备份；恢复后这些临时状态自动重建，配额/黑名单以数据库为准复核即可。
- 恢复目标库必须已存在（compose 首次启动已创建）；`--clean` 仅重建对象，不删库。

## 8. 升级发布

```bash
cd /opt/campusmind
git pull
cd frontend && npm ci && npm run build && cd ..       # 重建前端产物（caddy 即时生效，无需重启）
docker compose -f docker-compose.prod.yml build api worker
docker compose -f docker-compose.prod.yml up -d       # 滚动替换并应用新镜像
docker compose -f docker-compose.prod.yml exec api alembic upgrade head   # 如有新迁移
docker compose -f docker-compose.prod.yml ps          # 确认 healthy
```

## 9. 常用运维命令速查

```bash
# 服务状态与健康
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f api          # 任意服务名替换

# 数据库直连排障
docker compose -f docker-compose.prod.yml exec postgres psql -U campusmind -d campusmind

# 容器内手动备份（产物落 backups 卷 /backups）
docker compose -f docker-compose.prod.yml exec postgres \
  pg_dump -U campusmind -d campusmind -Fc -f /backups/manual_$(date +%Y%m%d).dump

# 重启单个服务 / 全部
docker compose -f docker-compose.prod.yml restart api
docker compose -f docker-compose.prod.yml restart
```