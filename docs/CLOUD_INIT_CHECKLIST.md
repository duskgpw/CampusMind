# 云主机初始化清单（华为云香港 · Ubuntu 22.04/24.04）

> 用途：CampusMind 阶段 8 首次上云。按顺序执行，每步给出验证方法；**全部完成后再启动应用**。
> 前提：已购买 4C8G 云主机（香港/免备案）、已准备域名。

## 0. 安全组（先做，避免把自己锁在外面）

| 规则 | 端口 | 源 | 说明 |
| --- | --- | --- | --- |
| SSH | 22 | **仅你的公网 IP** | 不要 0.0.0.0/0 |
| HTTP | 80 | 0.0.0.0/0 | Caddy 申请 ACME 证书需要 |
| HTTPS | 443 | 0.0.0.0/0 | 对外服务 |
| 其他 | — | 全部拒绝 | 数据库/Redis **不**开放公网 |

## 1. 系统基线

```bash
sudo apt update && sudo apt -y upgrade
sudo timedatectl set-timezone Asia/Shanghai
# 2G swap（4G 内存机器建议）
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

验证：`free -h` 显示 Swap 2.0Gi；`date` 为 CST。

## 2. 用户与 SSH 加固

```bash
sudo adduser deploy && sudo usermod -aG sudo deploy
sudo mkdir -p /home/deploy/.ssh && sudo chmod 700 /home/deploy/.ssh
# 把你的公钥写入 /home/deploy/.ssh/authorized_keys（600）
sudo sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
sudo systemctl restart ssh
```

验证：新开一个终端用 deploy 免密登录成功后，再关闭当前 root 会话。

## 3. Docker 与 Compose

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker deploy
# 日志轮转，防止磁盘被容器日志打满
sudo tee /etc/docker/daemon.json >/dev/null <<'JSON'
{ "log-driver": "json-file", "log-opts": { "max-size": "20m", "max-file": "3" } }
JSON
sudo systemctl restart docker
```

验证：`docker version` 有 Server 段；`docker compose version` 有 v2。

## 4. 目录与配置

```bash
sudo mkdir -p /opt/campusmind && sudo chown deploy:deploy /opt/campusmind
cd /opt/campusmind
# 上传以下文件（scp/rsync，勿用明文邮件）：
#   docker-compose.prod.yml  deploy/Caddyfile  deploy/scripts/backup.sh  deploy/scripts/restore.sh  .env
```

`.env` 必填项（**不要提交到 Git**）：

```ini
ENV=prod
SITE_DOMAIN=your.domain.com
JWT_SECRET=<随机 32+ 字节>
APP_MASTER_KEY=<base64，解码后必须 32 字节>
POSTGRES_PASSWORD=<强密码>
# 模型：主备 + Embedding（真实 Key）
```

生成 `APP_MASTER_KEY`：`python3 -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())"`

## 5. 域名解析

在 DNS 服务商添加 A 记录：`your.domain.com → <云主机公网 IP>`。

验证：`dig +short your.domain.com` 返回该 IP（生效后再继续，否则 Caddy 申请证书会失败）。

## 6. 首次启动（按序）

```bash
cd /opt/campusmind
docker compose -f docker-compose.prod.yml up -d
docker compose -f docker-compose.prod.yml ps        # 全部 healthy/Up
docker compose -f docker-compose.prod.yml exec api alembic upgrade head
docker compose -f docker-compose.prod.yml exec api python -m app.cli seed-v11-demo   # 可选：演示数据
curl -fsS https://your.domain.com/api/v1/health     # {"status":"healthy",...}
```

> Caddy 会在首次访问时自动申请证书（需 80/443 可达）。若失败：`docker compose logs caddy | tail -50`。

## 7. 上线验收（外网实测，逐项留证）

1. HTTPS 锁正常、`http→https` 跳转
2. `GET /api/v1/health` → healthy（db/redis up）
3. 登录 → 提问 → 流式回答 + 【资料N】引用卡片
4. 上传一份 PDF → 状态 READY → 管理端切片预览非空
5. 个人日程编辑保存 200；新注册用户打开档案 200
6. 对话发起报修 → 确认 → 工单落库（楼栋/房间）
7. 管理端 Agent `/test` 返回真实探测结果；模型主备切换（故障注入）→ `is_fallback=true`
8. 审计日志可见且敏感字段脱敏

## 8. 备份与容灾

```bash
# 每日 03:00 备份（deploy 用户 crontab）
0 3 * * * cd /opt/campusmind && COMPOSE_FILE=docker-compose.prod.yml COMPOSE_PROJECT=campusmind BACKUP_DIR=/opt/campusmind/backups bash deploy/scripts/backup.sh >> /var/log/campusmind-backup.log 2>&1
```

- **`APP_MASTER_KEY` 必须与备份分开离线保管**（丢失则加密字段不可解密）。
- 首次上云后完整演练一次 `restore.sh`（会短暂停服）：`bash deploy/scripts/restore.sh backups/db_xxx.dump backups/uploads_xxx.tar.gz`
- 备份保留 14 天（脚本 `RETENTION_DAYS`）。

## 9. 常见故障速查

| 现象 | 排查 |
| --- | --- |
| 证书申请失败 | DNS 未生效 / 80 端口被封 / Caddy 日志 |
| 容器调模型超时 | 云主机出网策略（无需本地 TLS 桥，云端直连正常） |
| `/api/v1/health` 503 | `compose ps` 看 db/redis；`logs postgres` |
| 迁移失败 | `alembic current` → `alembic history`；空库先 `upgrade head` |
| 磁盘涨满 | `docker system df`；日志轮转是否生效；备份目录清理 |

## 10. 上线后

- 关闭演示重置：确认 `ENV=prod`（`demo_router` 不挂载，接口 404）
- 收紧安全组 SSH 源 IP；禁用 root 登录
- 把公网 URL/截图/视频回填 `evidence/10-competition-demo/`
- 46 项验收核对表逐项改为「已验证（附外网证据）」