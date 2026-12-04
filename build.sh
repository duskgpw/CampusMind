#!/usr/bin/env bash
# CampusMind Phase E 轻量编译检查（仅编译，不运行测试）
set -e
cd "$(dirname "$0")"

echo "=== [1/2] Python 语法编译检查（backend） ==="
python -m compileall -q backend/app backend/tests 2>&1 || { echo "PY_COMPILE_FAIL"; exit 1; }
echo "PY_COMPILE_OK"

echo "=== [2/2] TypeScript 构建检查（frontend） ==="
if [ ! -d frontend/node_modules ]; then
  echo "npm install (首次)..."
  (cd frontend && npm install --no-audit --no-fund)
fi
(cd frontend && npm run build) || { echo "TS_BUILD_FAIL"; exit 1; }
echo "TS_BUILD_OK"

echo "=== BUILD_CHECK_ALL_PASSED ==="