$ErrorActionPreference = "Continue"
$env:MSYS_NO_PATHCONV = "1"
Write-Output "=== STEP 1: run test_security.py (fast chain check) ==="
docker run --rm -v "D:/CampusMind/backend:/app" -w /app `
  -e TEST_DATABASE_URL="postgresql+asyncpg://campusmind:campusmind@host.docker.internal:5432/campusmind_test" `
  -e DATABASE_URL="postgresql+asyncpg://campusmind:campusmind@host.docker.internal:5432/campusmind_test" `
  -e TEST_REDIS_URL="redis://host.docker.internal:6379/15" `
  -e REDIS_URL="redis://host.docker.internal:6379/15" `
  campusmind-api:latest sh -c "python -m pytest tests/test_security.py -q --tb=short -p no:cacheprovider"
Write-Output "=== EXIT CODE: $LASTEXITCODE ==="