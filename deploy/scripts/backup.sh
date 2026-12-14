#!/usr/bin/env bash
# CampusMind 生产备份脚本（R10）
# 内容：PostgreSQL pg_dump -Fc 全量备份 + uploads 卷 tar 归档 + 14 天滚动清理
# 执行位置：部署仓库所在宿主机（Linux），需具备 docker CLI 与 compose v2 插件
# 用法：deploy/scripts/backup.sh [--help]
# 定时任务（crontab -e）示例：
#   0 3 * * * cd /opt/campusmind && ./deploy/scripts/backup.sh >> ./backups/backup.log 2>&1
#
# 重要：备份产物只包含数据库与 uploads 卷，不包含 .env 中的 APP_MASTER_KEY。
# APP_MASTER_KEY 必须离线单独保管，并与对应日期的备份同步留存；
# 恢复时密钥不一致会导致已加密字段无法解密，备份等同失效。

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

COMPOSE_FILE="${COMPOSE_FILE:-$REPO_ROOT/docker-compose.prod.yml}"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-campusmind}"
BACKUP_DIR="${BACKUP_DIR:-$REPO_ROOT/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
ENV_FILE="${ENV_FILE:-$REPO_ROOT/.env}"

case "${1:-}" in
  -h|--help)
    echo "用法: $0"
    echo "环境变量: COMPOSE_FILE / COMPOSE_PROJECT / BACKUP_DIR / RETENTION_DAYS / ENV_FILE"
    exit 0
    ;;
esac

# 从 .env 逐行提取 PG 连接信息（不 source 整个文件，避免特殊内容中断脚本）；缺省与 C-ENV-CONFIG@1 一致
env_of() { grep -E "^${1}=" "$ENV_FILE" 2>/dev/null | tail -n1 | cut -d= -f2- || true; }
PG_USER="$(env_of POSTGRES_USER)"; PG_USER="${PG_USER:-campusmind}"
PG_DB="$(env_of POSTGRES_DB)"; PG_DB="${PG_DB:-campusmind}"

TS="$(date +%Y%m%d_%H%M%S)"
DB_FILE="$BACKUP_DIR/db_${TS}.dump"
UPLOADS_FILE="$BACKUP_DIR/uploads_${TS}.tar.gz"
DB_TMP="$DB_FILE.tmp"
UPLOADS_TMP="$UPLOADS_FILE.tmp"
UPLOADS_VOLUME="${COMPOSE_PROJECT}_uploads"

mkdir -p "$BACKUP_DIR"

# 任一步失败时清理半成品，避免把不完整的 .tmp（或 tar 中断产物）当作可用备份
cleanup() { rm -f "$DB_TMP" "$UPLOADS_TMP"; }
trap cleanup EXIT

compose() { docker compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" "$@"; }

echo "[backup] 1/3 PostgreSQL -> $DB_FILE"
if ! compose exec -T postgres pg_dump -U "$PG_USER" -d "$PG_DB" -Fc > "$DB_TMP"; then
  echo "[backup] 错误：pg_dump 失败，未更新 $DB_FILE" >&2
  exit 1
fi
if [ ! -s "$DB_TMP" ]; then
  echo "[backup] 错误：pg_dump 产出为空文件，未更新 $DB_FILE" >&2
  exit 1
fi
# pg_restore -l 读取归档目录，可发现截断/损坏的 dump；校验通过才原子落盘
if ! compose exec -T postgres pg_restore -l < "$DB_TMP" > /dev/null 2>&1; then
  echo "[backup] 错误：dump 目录校验失败（归档损坏或截断），保留原 $DB_FILE" >&2
  exit 1
fi
mv -f "$DB_TMP" "$DB_FILE"

echo "[backup] 2/3 uploads 卷 -> $UPLOADS_FILE"
# 在 api 容器内用 GNU tar 直读已挂载的 uploads 卷：无需拉取外部工具镜像，
# 离线/受限网络环境同样可用（此前依赖 alpine 镜像在无外网时失败）
if ! compose exec -T api tar czf - -C /storage/uploads . > "$UPLOADS_TMP"; then
  echo "[backup] 错误：uploads 归档失败（检查 api 容器与 uploads 卷挂载）" >&2
  exit 1
fi
mv -f "$UPLOADS_TMP" "$UPLOADS_FILE"

echo "[backup] 3/3 清理 ${RETENTION_DAYS} 天前的备份"
find "$BACKUP_DIR" -type f \( -name 'db_*.dump' -o -name 'uploads_*.tar.gz' \) \
  -mtime "+$RETENTION_DAYS" -print -delete

echo "[backup] 完成：$DB_FILE"
echo "[backup] 完成：$UPLOADS_FILE"
echo "[backup] 重要：APP_MASTER_KEY 不在备份内，请离线单独保管并与本次备份同步留存"