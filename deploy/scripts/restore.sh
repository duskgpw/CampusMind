#!/usr/bin/env bash
# CampusMind 生产恢复脚本（R10）——backup.sh 的逆操作
# 用法：deploy/scripts/restore.sh [--help] <db_dump 文件> [uploads tar.gz 文件]
# 行为：校验 dump → 确认 → 停 api/worker → 重建数据库并安装 pgvector/pgcrypto
#       → pg_restore 恢复 → 清空 Redis 逻辑库 →（可选）恢复 uploads 卷 → 重启服务
# 兜底：脚本任意步骤失败（含 Ctrl-C）都会经 EXIT trap 尝试拉起 api/worker，避免长时间停机
# 警告：重建数据库会删除现有全部对象，属破坏性操作；务必先在测试环境完成恢复演练

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

COMPOSE_FILE="${COMPOSE_FILE:-$REPO_ROOT/docker-compose.prod.yml}"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-campusmind}"
ENV_FILE="${ENV_FILE:-$REPO_ROOT/.env}"

usage() {
  echo "用法: $0 <db_dump 文件> [uploads tar.gz 文件]" >&2
  echo "环境变量: COMPOSE_FILE / COMPOSE_PROJECT / ENV_FILE / FORCE=1（跳过交互确认）" >&2
}

case "${1:-}" in
  -h|--help)
    usage
    exit 0
    ;;
esac

if [ "$#" -lt 1 ]; then
  usage
  exit 1
fi

DB_FILE="$1"
if [ ! -s "$DB_FILE" ]; then
  echo "错误: 数据库备份文件不存在或为空: $DB_FILE" >&2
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

compose() { docker compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" "$@"; }

# 失败兜底：只有正常走完全部步骤才置 1，否则 EXIT 时重新拉起应用服务
RESTORE_SUCCEEDED=0
on_exit() {
  local rc=$?
  if [ "$RESTORE_SUCCEEDED" -ne 1 ]; then
    echo "[restore] 恢复未成功完成（exit=$rc），尝试重新拉起 api/worker" >&2
    compose start api worker \
      || echo "[restore] 警告：api/worker 拉起失败，请人工执行 docker compose -p $COMPOSE_PROJECT start api worker" >&2
  fi
}
trap on_exit EXIT

echo "[restore] 0/4 校验 dump 归档目录（不修改任何数据）"
if ! compose exec -T postgres pg_restore -l < "$DB_FILE" > /dev/null 2>&1; then
  echo "错误: dump 归档损坏或不可读，已中止恢复: $DB_FILE" >&2
  exit 1
fi

if [ "${FORCE:-0}" != "1" ]; then
  read -r -p "即将重建数据库 ${PG_DB}$( [ -n "$UPLOADS_FILE" ] && echo " 与 uploads 卷" )，输入 YES 继续: " CONFIRM
  [ "$CONFIRM" = "YES" ] || { echo "已取消"; exit 1; }
fi

echo "[restore] 1/4 停止应用服务（api/worker）"
compose stop api worker

# 重建数据库：--clean 覆盖旧对象时 pgvector 的 extension 依赖常导致 DROP 失败，
# 直接 DROP/CREATE DATABASE 可彻底清理；随后预装扩展，兼容不含 CREATE EXTENSION 的旧备份。
echo "[restore] 2/4 重建数据库 ${PG_DB} 并安装扩展 vector/pgcrypto"
compose exec -T postgres psql -U "$PG_USER" -d postgres -v ON_ERROR_STOP=1 \
  -c "DROP DATABASE IF EXISTS \"${PG_DB}\" WITH (FORCE);" \
  -c "CREATE DATABASE \"${PG_DB}\" OWNER \"${PG_USER}\";"
compose exec -T postgres psql -U "$PG_USER" -d "$PG_DB" -v ON_ERROR_STOP=1 \
  -c "CREATE EXTENSION IF NOT EXISTS vector;" \
  -c "CREATE EXTENSION IF NOT EXISTS pgcrypto;"

echo "[restore] 3/4 恢复 PostgreSQL（pg_restore）"
compose exec -T postgres pg_restore -U "$PG_USER" -d "$PG_DB" \
  --no-owner --no-privileges < "$DB_FILE"

if [ -n "$UPLOADS_FILE" ]; then
  echo "[restore] 4/4 恢复 uploads 卷（清空后解包覆盖）"
  # 用 api 容器内的 GNU tar 解包：无需拉取外部工具镜像，离线/受限网络环境同样可用
  # （此前依赖 alpine:3.20，在 Docker Hub 不可达时恢复中断且 uploads 保持旧内容）
  compose start api >/dev/null 2>&1 || true
  if ! compose exec -T api sh -c 'rm -rf /storage/uploads/* /storage/uploads/.[!.]* 2>/dev/null; tar xzf - -C /storage/uploads' < "$UPLOADS_FILE"; then
    echo "错误: uploads 卷恢复失败（检查 api 容器与归档完整性）" >&2
    exit 1
  fi
else
  echo "[restore] 4/4 未提供 uploads 归档，跳过该步骤"
fi

# Redis 中的限流计数/黑名单/ARQ 队列与新库状态不再匹配，清空当前逻辑库避免引用已消失的记录
echo "[restore] 清空 Redis 当前逻辑库（FLUSHDB）"
compose exec -T redis redis-cli FLUSHDB

echo "[restore] 重启应用服务（api/worker）"
compose start api worker
RESTORE_SUCCEEDED=1

echo "[restore] 完成。请验证 GET /api/v1/health 与登录功能。"