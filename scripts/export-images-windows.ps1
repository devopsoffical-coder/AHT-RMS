$ErrorActionPreference = "Stop"
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }
New-Item -ItemType Directory -Force -Path "offline-bundle" | Out-Null
docker compose build
if ($LASTEXITCODE -ne 0) { throw "Build failed. Run this on a connected build machine." }
docker pull postgres:16-alpine
if ($LASTEXITCODE -ne 0) { throw "Could not obtain PostgreSQL image." }
docker save -o "offline-bundle/aht-rms-images.tar" aht-rms-backend:offline aht-rms-frontend:offline postgres:16-alpine
if ($LASTEXITCODE -ne 0) { throw "Docker image export failed." }
Copy-Item ".env.example" "offline-bundle/.env.example" -Force
Copy-Item "docker-compose.yml" "offline-bundle/docker-compose.yml" -Force
Write-Host "Offline image bundle created. Copy this folder and the source/config files to the offline server. Never put real .env secrets in the bundle."
