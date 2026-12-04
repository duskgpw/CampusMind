#!/usr/bin/env bash
# CampusMind 生产恢复脚本（R10）——backup.sh 的逆操作
# 用法：deploy/scripts/restore.sh <db_dump 文件> [uploads tar.gz 文件]
# 行为：确认 → 停 api/worker → pg_restore --clean 覆盖恢复 → （可选）恢复 uploads 卷 → 重启服务
# 警告：--clean 会删除现有数据库对象后重建，属破坏性操作；务必先在测试环境完成恢复演练

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

COMPOSE_FILE="${COMPOSE_FILE:-$REPO_ROOT/docker-compose.prod.yml}"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-campusmind}"
ENV_FILE="${ENV_FILE:-$REPO_ROOT/.env}"

if [ "$#" -lt 1 ]; then
  echo "用法: $0 <db_dump 文件> [uploads tar.gz 文件]" >&2
  exit 1
fi

DB_FILE="$1"
if [ ! -f "$DB_FILE" ]; then
  echo "错误: 数据库备份文件不存在: $DB_FILE" >&2
  exit 1
fi
UPLOADS_FILE="${2:-}"
if [ -n "$UPLOADS_FILE" ] && [ ! -f "$UPLOADS_FILE" ]; then
  echo "错误: uploads 归档文件不存在: $UPLOADS_FILE" >&2
  exit 1
fi

env_of() { grep -E "^${1}=" "$ENV_FILE" 2>/dev/null | tail -n1 | cut -d= -f2- || true; }
PG_USER="$(env_of POSTGRES_USER)"; PG_USER="${PG_USER:-campusmind}"
PG_DB="$(env_of POSTGRES_DB)"; PG_DB="${PG_DB:-campusmind}"

if [ "${FORCE:-0}" != "1" ]; then
  read -r -p "即将覆盖数据库 ${PG_DB}$( [ -n "$UPLOADS_FILE" ] && echo " 与 uploads 卷" )，输入 YES 继续: " CONFIRM
  [ "$CONFIRM" = "YES" ] || { echo "已取消"; exit 1; }
fi

compose() { docker compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" "$@"; }

echo "[restore] 停止应用服务（api/worker）"
compose stop api worker

echo "[restore] 1/3 恢复 PostgreSQL（--clean --if-exists）"
compose exec -T postgres pg_restore -U "$PG_USER" -d "$PG_DB" \
  --clean --if-exists --no-owner < "$DB_FILE"

if [ -n "$UPLOADS_FILE" ]; then
  echo "[restore] 2/3 恢复 uploads 卷（清空后解包覆盖）"
  docker run --rm \
    -v "${COMPOSE_PROJECT}_uploads:/data" \
    -v "$(cd "$(dirname "$UPLOADS_FILE")" && pwd):/backup:ro" \
    -e ARCHIVE="/backup/$(basename "$UPLOADS_FILE")" \
    alpine:3.20 sh -c 'cd /data && find . -mindepth 1 -maxdepth 1 -exec rm -rf {} + && tar xzf "$ARCHIVE" -C /data'
else
  echo "[restore] 2/3 未提供 uploads 归档，跳过该步骤"
fi

echo "[restore] 3/3 重启应用服务（api/worker）"
compose start api worker

echo "[restore] 完成。请验证 GET /api/v1/health 与登录功能。"