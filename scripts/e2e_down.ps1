# CampusMind 阶段5 E2E 环境停止并清理（保留 PG/Redis）
# 仅移除 E2E 三容器，不动 campusmind-postgres / campusmind-redis。
foreach ($n in @("campusmind-e2e-web", "campusmind-e2e-api", "mockllm")) {
    if ((docker ps -a --filter "name=$n" --format "{{.Names}}") -eq $n) {
        docker stop $n | Out-Null
        docker rm $n | Out-Null
        Write-Host "removed $n"
    }
}