# CampusMind 阶段5 E2E 环境一键启动（Windows PowerShell）
# 前置：Docker 可用；campusmind-postgres / campusmind-redis 已运行；镜像 campusmind-api:latest、node:20-alpine 已存在。
# 产物：mockllm(8790) + campusmind-e2e-api(8000) + campusmind-e2e-web(5173)，均 --restart unless-stopped。
$ErrorActionPreference = "Stop"
$root = "D:\CampusMind"

foreach ($n in @("campusmind-e2e-web", "campusmind-e2e-api", "mockllm")) {
    if ((docker ps -a --filter "name=$n" --format "{{.Names}}") -eq $n) {
        docker stop $n | Out-Null
        docker rm $n | Out-Null
    }
}

# 1) Mock LLM/Embedding（三模式）容器
docker run -d --name mockllm --network campusmind_default `
    -v "$root\scripts:/scripts" -p 8790:8790 --restart unless-stopped `
    campusmind-api:latest python /scripts/mock_llm_sse.py --host 0.0.0.0 --port 8790

# 2) API 容器（挂载后端源码；ENV=dev + NET_GUARD_ALLOW_HOSTS 放行 mock 主机；发布 8000）
docker run -d --name campusmind-e2e-api --network campusmind_default -p 8000:8000 `
    -v "$root\backend:/app" -v "$root\scripts:/scripts" --env-file "$root\.env" `
    -e ENV=dev -e NET_GUARD_ALLOW_HOSTS=mockllm,host.docker.internal `
    -e DATABASE_URL=postgresql+asyncpg://campusmind:campusmind@postgres:5432/campusmind `
    -e REDIS_URL=redis://redis:6379/0 `
    -e INITIAL_ADMIN_EMAIL=demo@ynufe.edu.cn -e INITIAL_ADMIN_PASSWORD=Demo123456 `
    --restart unless-stopped `
    campusmind-api:latest uvicorn app.main:app --host 0.0.0.0 --port 8000

Start-Sleep -Seconds 8

# 3) 种子：默认租户/配额/分类/Agent + 演示管理员；模型配置/会话
docker exec campusmind-e2e-api python -m app.cli init-system
docker exec -w /app -e PYTHONPATH=/app campusmind-e2e-api python /scripts/seed_e2e.py

# 4) 构建前端（宿主 node_modules）并提供 SPA 静态+代理容器（/api -> api 容器）
Push-Location "$root\frontend"; npm run build; Pop-Location
docker run -d --name campusmind-e2e-web --network campusmind_default -p 5173:5173 `
    -v "$root\frontend\dist:/web/dist:ro" -v "$root\scripts:/scripts" `
    --restart unless-stopped `
    node:20-alpine node /scripts/serve_spa_proxy.mjs --port 5173 --dist /web/dist --api http://campusmind-e2e-api:8000

Start-Sleep -Seconds 2
Write-Host "health:" (Invoke-RestMethod http://localhost:8000/api/v1/health | ConvertTo-Json -Compress)
Write-Host "UI: http://localhost:5173   demo@ynufe.edu.cn / Demo123456"