#!/usr/bin/env bash
# CampusMind 生产备份脚本（R10）
# 内容：PostgreSQL pg_dump -Fc 全量备份 + uploads 卷 tar 归档 + 14 天滚动清理
# 执行位置：部署仓库所在宿主机（Linux），需具备 docker CLI 与 compose v2 插件
# 用法：deploy/scripts/backup.sh
# 定时任务（crontab -e）示例：
#   0 3 * * * cd /opt/campusmind && ./deploy/scripts/backup.sh >> ./backups/backup.log 2>&1

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

COMPOSE_FILE="${COMPOSE_FILE:-$REPO_ROOT/docker-compose.prod.yml}"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-campusmind}"
BACKUP_DIR="${BACKUP_DIR:-$REPO_ROOT/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
ENV_FILE="${ENV_FILE:-$REPO_ROOT/.env}"

# 从 .env 逐行提取 PG 连接信息（不 source 整个文件，避免特殊内容中断脚本）；缺省与 C-ENV-CONFIG@1 一致
env_of() { grep -E "^${1}=" "$ENV_FILE" 2>/dev/null | tail -n1 | cut -d= -f2- || true; }
PG_USER="$(env_of POSTGRES_USER)"; PG_USER="${PG_USER:-campusmind}"
PG_DB="$(env_of POSTGRES_DB)"; PG_DB="${PG_DB:-campusmind}"

TS="$(date +%Y%m%d_%H%M%S)"
DB_FILE="$BACKUP_DIR/db_${TS}.dump"
UPLOADS_FILE="$BACKUP_DIR/uploads_${TS}.tar.gz"
UPLOADS_VOLUME="${COMPOSE_PROJECT}_uploads"

mkdir -p "$BACKUP_DIR"

echo "[backup] 1/3 PostgreSQL -> $DB_FILE"
docker compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" exec -T postgres \
  pg_dump -U "$PG_USER" -d "$PG_DB" -Fc > "$DB_FILE"

echo "[backup] 2/3 uploads 卷 -> $UPLOADS_FILE"
docker run --rm \
  -v "$UPLOADS_VOLUME:/data:ro" \
  -v "$BACKUP_DIR:/backup" \
  alpine:3.20 tar czf "/backup/$(basename "$UPLOADS_FILE")" -C /data .

echo "[backup] 3/3 清理 ${RETENTION_DAYS} 天前的备份"
find "$BACKUP_DIR" -type f \( -name 'db_*.dump' -o -name 'uploads_*.tar.gz' \) \
  -mtime "+$RETENTION_DAYS" -print -delete

echo "[backup] 完成：$DB_FILE"
echo "[backup] 完成：$UPLOADS_FILE"