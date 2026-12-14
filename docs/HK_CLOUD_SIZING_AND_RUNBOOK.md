# CampusMind 香港云服务器选型与运维方案（v1.0）

- 适用对象：CampusMind 校园 AI 平台（FastAPI + PG/pgvector + Redis + ARQ Worker + Caddy + React SPA，5 容器）
- 场景假设：高校比赛演示与答辩（2026-12-17 冻结），后续可能延续为小规模真实使用
- 价格均为 **2026-12 香港区参考区间**，实际以下单页为准（汇率/促销波动）

---

## 0. 待确认信息（影响选型，请补充）

| # | 待确认 | 对选型的影响 | 若无信息时的默认假设 |
| --- | --- | --- | --- |
| 1 | 预计并发（同时在线/同时提问） | 决定 CPU 与 PG 连接数 | 默认 **≤10 并发**（评委+演示） |
| 2 | 月访问量/日提问量 | 决定流量包 vs 按流量 | 默认 **<50 GB/月** |
| 3 | 主要用户地区 | 决定线路/CDN | 默认 **中国大陆（云南为主）+ 少量香港本地** |
| 4 | 预算区间 | 决定 Lighthouse vs ECS | 默认 **≤¥400/月** |
| 5 | 是否需要域名与 ICP | 香港免备案，仍需域名与证书 | 默认 **自有域名 + Caddy 自动 HTTPS** |
| 6 | 数据合规（是否存个人信息） | 决定备份加密与留存期 | 默认 **仅演示数据，无真实个人敏感信息** |
| 7 | 运维经验 | 决定托管方式 | 默认 **可用命令行，但不熟内核调优 → 给出完整脚本** |

---

## 1. 实例规格选型（三档）

| 档位 | 规格 | 适用 | 优点 | 缺点 | 月成本（参考） |
| --- | --- | --- | --- | --- | --- |
| **A 演示最小** | Lighthouse 2C4G / 系统盘 60G / 30Mbps 峰值 / 1TB 流量 | 纯演示、单机、无压测 | 最便宜、带宽大、开箱即用 | 无 VPC 自定义、难做负载均衡、性能上限低 | **¥60–120** |
| **B 推荐** | **Lighthouse 4C8G / 80G / 30Mbps 峰值 / 1.5TB** 或 **ECS c6.xlarge.2(4U8G) + 100G 数据盘 + 5Mbps 固定带宽** | 本项目当前形态（5 容器、PG 8G 内存友好、Embedding 与文档解析吃 CPU） | 内存够 PG+Redis+api+worker；解析 PDF/Word 不抖动 | ECS 带宽小（5Mbps≈625KB/s），首屏和上传较慢；Lighthouse 规格不可细调 | **¥180–380** |
| **C 余量型** | ECS 8C16G + 200G 数据盘 + 10Mbps | 多校 SaaS 预演、并发 30+ | 可跑压测、可拆库 | 成本翻倍，演示期浪费 | **¥700–1200** |

**结论：比赛演示期选 B。** 若只求"能跑通并录屏"，A 足够；若准备答辩后继续给学院真用，选 B 的 ECS 形态（可加数据盘、可换带宽、可上 VPC）。

### 带宽与流量怎么选
- **固定带宽 5Mbps**：适合"人少但每次请求大"（SSE 长连接、上传 PDF）。5Mbps ≈ 625KB/s，并发 3–5 个流式回答会排队；演示可接受。
- **按流量计费**：适合流量低、突发高。注意香港按流量单价明显高于大陆，50GB 可能就要 ¥30–60。
- **Lighthouse 峰值带宽**（30Mbps 峰值/1.5TB）：演示期综合最优，代价是带宽为共享峰值、晚高峰可能降速。

### 地域与线路
- 地域固定 **香港（cn-hongkong）**；可用区任选（单机无差别）。
- 线路：华为云默认 **全动态 BGP**，国内华南（云南）到香港 RTT 约 **30–60ms**，可用；华北/华东约 45–80ms。
- 若答辩现场国内网络抖动明显：优先 **Lighthouse（大陆优化线路通常更好）**，或开 **全球加速 GA**（成本另计，演示期不建议）。
- **免备案**：香港地域无需 ICP，但域名仍要解析（A 记录）才能签证书。

---

## 2. 购买后完整操作流程

> 详细命令见 `docs/CLOUD_INIT_CHECKLIST.md`（10 节：安全组→系统→SSH→Docker→配置→DNS→首启→验收→备份→故障速查）。以下为**流程骨架与顺序理由**。

1. **购买**：选地域香港 → 选镜像 Ubuntu 22.04 LTS → 设置 root 密码/密钥 → 购买时先选"按带宽 5Mbps"或"按流量"，拿到公网 IP。
2. **安全组先配**（否则后续可能把自己锁外面）：22 仅你的 IP；80/443 全开；其余拒绝。
3. **系统初始化**：时区 Asia/Shanghai、2G swap、`apt upgrade`、建 `deploy` 用户、**禁用密码登录**。
4. **装 Docker + compose 插件**：配日志轮转（`max-size 20m×3`），否则日志会吃满系统盘。
5. **域名解析**：`A 记录 → 公网 IP`，`dig` 确认生效（**证书申请前必须生效**）。
6. **上传代码与配置**：`/opt/campusmind`，放 `docker-compose.prod.yml`、`deploy/Caddyfile`、`deploy/scripts/*.sh`、`.env`（含真实 Key，禁止入库）。
7. **启动**：`compose up -d` → `alembic upgrade head` →（可选）`seed-v11-demo` → `curl https://域名/api/v1/health`。
8. **外网验收 8 项**：HTTPS 锁、health、登录、流式+引用、上传→READY、日程/档案 200、报修落库、Agent `/test` + 主备双流水。
9. **备份与演练**：配 cron 每日 03:00；完整跑一次 `restore.sh`（会短暂停服）。
10. **回填证据**：公网 URL/截图/视频回填 `evidence/10-competition-demo/`；46 项中 G-01~G-04 转 ✅。

---

## 3. 系统与运行环境调优（4C8G 基线）

### 3.1 内核与系统
```bash
timedatectl set-timezone Asia/Shanghai
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
sysctl -w vm.swappiness=10          # 8G 内存下尽量不用 swap，留作应急
sysctl -w vm.overcommit_memory=1    # Redis fork 建议
sysctl -w net.core.somaxconn=1024
echo 'vm.swappiness=10' > /etc/sysctl.d/99-campusmind.conf
```
> 不要随手改 `tcp_tw_reuse`/`tcp_tw_recycle`：现代内核与 NAT 环境下收益低、风险高。

### 3.2 容器资源限制（关键，防一容器拖垮全机）
在 prod compose 中为服务加：
- `api`: `mem_limit: 2g`，`cpus: 2`
- `worker`: `mem_limit: 3g`（PDF/Word 解析峰值），`cpus: 1.5`
- `postgres`: `mem_limit: 2.5g`（`shared_buffers` 1G）
- `redis`: `mem_limit: 512m`，并设 `maxmemory 384mb` + `maxmemory-policy noeviction`
  （**不能用 allkeys-lru**：本项目 Redis 存额度计数与 ARQ 队列，被驱逐会导致计费/任务异常）

### 3.3 PostgreSQL（pgvector）参数
```
shared_buffers=1GB
effective_cache_size=3GB
work_mem=32MB
maintenance_work_mem=256MB
max_connections=100
random_page_cost=1.1          # SSD
```
- 向量检索已由应用侧 `SET LOCAL hnsw.ef_search=100`；700+ 切片规模下无需额外调参。
- 迁移必须跑 `alembic upgrade head`（CI 已加 0001→0006 往返验证）。

### 3.4 Caddy（HTTPS + 流式）
- 自动 ACME 证书（80/443 必须可达）。
- `request_body max_size 25MB`（与后端上传限制一致）。
- SSE 需关闭缓冲并放宽读超时（Caddy 默认已流式；若前面再加 CDN/反代要显式 `flush_interval -1`）。
- 建议在 `reverse_proxy` 上加 `header_up X-Real-IP {remote_host}`（已配），后端已按可信代理解析。

---

## 4. 监控与告警（最小可用集）

| 层 | 工具 | 指标/阈值 |
| --- | --- | --- |
| 云监控 | 华为云 CES（免费） | CPU>80% 持续5m、内存>85%、磁盘>80%、EIP 带宽打满 |
| 端口/HTTPS | 云拨测或 Uptime Kuma（自建） | `https://域名/api/v1/health` 非 200/超 3s |
| 应用 | 内置 | `/api/v1/health` 返回 `db/redis` 状态（依赖宕机=503） |
| 数据库 | SQL 定时 | `pg_stat_activity` 连接数 >80、`idle in transaction` >2 条 |
| Redis | `redis-cli info` | `used_memory` >80% maxmemory、`blocked_clients` |
| 队列 | ARQ | 队列堆积（`llen arq:queue`）>20 或最老任务 >5min |
| 磁盘 | cron 脚本 | 剩余 <20% 告警（备份与日志是主要增长源） |

告警渠道：短信/邮件 + 一个 IM webhook，避免"告警只发到没人看的邮箱"。

---

## 5. 备份与恢复

| 项 | 方案 |
| --- | --- |
| 数据库 | 每日 03:00 `backup.sh`（`.tmp` → `pg_restore -l` 校验 → 原子落盘），保留 14 天 |
| uploads | 同脚本容器内 tar（无外部镜像依赖） |
| 异地 | 备份 + `APP_MASTER_KEY` **离线**另存；可选上传 OBS 桶（服务端加密），保留 30 天 |
| 恢复 | `restore.sh`：dump 预检 → 停服务 → DROP/CREATE+扩展 → pg_restore → uploads → `FLUSHDB` → 起服务（trap 兜底必拉起） |
| 演练 | 上云首周完整跑一次并在低峰期；记录 RTO（实测本地约 60–90s）与 RPO（≤24h，取决于备份频率） |

> **`APP_MASTER_KEY` 丢失 = 加密字段（模型 API Key）永久不可解**。这是本项目最容易踩的灾备坑。

---

## 6. 日常运维（每周 10 分钟）

1. `docker compose ps` 全 healthy；`/health` 200
2. `df -h` 磁盘 >20% 余量；`docker system df` 清理无用镜像（`prune` 前确认）
3. 看 7 天错误日志：`docker compose logs --since 168h api | grep -i error`
4. 备份清单：最近 3 天备份存在且大小正常（异常大小=备份失败先兆）
5. 月度：`apt upgrade` + 重建镜像滚动发布（`compose up -d --build` 会短暂中断，选低峰）
6. 证书：Caddy 自动续期，抽查 30 天内到期时间（`echo | openssl s_client -connect 域名:443 2>/dev/null | openssl x509 -noout -dates`）

---

## 7. 方案对比与注意事项

| 对比项 | Lighthouse 4C8G | ECS 4U8G + 5Mbps | 阿里云/腾讯云香港 | 海外 VPS(DO/Linode) |
| --- | --- | --- | --- | --- |
| 大陆访问质量 | 好（常带优化线路） | 好（BGP） | 好 | 一般（绕路，RTT 60–120ms） |
| 带宽 | 峰值 30Mbps/1.5TB | 5Mbps 固定（小） | 按需 | 1Gbps 共享，实际一般 |
| 价格 | 最低 | 中 | 中高 | 低 |
| 扩展性 | 弱（不可加盘/拆 VPC） | 强（可加盘、VPC、快照） | 强 | 中 |
| 本项目适配 | **演示首选** | **长期首选** | 可用 | 不推荐（延迟+合规） |
| 注意 | 峰值带宽晚高峰可能降速 | 5Mbps 下并发流式会排队 | 需核对免备案与计费 | 数据出境合规、备份慢 |

**注意事项（按踩坑概率排序）**
1. **先开 80/443、先解析域名，再启动 Caddy**，否则证书申请失败反复重试。
2. **安全组 22 千万不要全开**；云主机每天被扫。
3. **Docker 日志不限大小**会把 60G 系统盘吃满（本项目 worker 日志较多）。
4. **Redis 不要用 LRU 驱逐**（会破坏额度/队列语义）。
5. **`.env` 与 `APP_MASTER_KEY` 不进 Git、不进聊天工具**（仓库已公开，务必保持忽略）。
6. **香港免备案 ≠ 无合规**：若后续存真实学生个人信息，需评估《个人信息保护法》与校方数据要求。
7. **演示前一周冻结变更**：12-17 冻结，12-15 前完成一次完整演练并录屏备份，避免现场网络/证书事故。

---

## 8. 一句话建议

> **演示期**：华为云香港 **Lighthouse 4C8G（30Mbps 峰值/1.5TB）**，Ubuntu 22.04 + Docker + Caddy，按本文 §3 调参，月成本约 **¥180–300**，足够 10 并发流畅跑完 13 镜演示。
> **答辩后继续使用**：换 **ECS c6.xlarge.2（4U8G）+ 100G 数据盘**，带宽升到 10Mbps 或按流量，获得可扩展与快照能力。