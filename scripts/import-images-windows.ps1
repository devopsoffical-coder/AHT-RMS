$ErrorActionPreference = "Stop"
$bundle = "offline-bundle/aht-rms-images.tar"
if (-not (Test-Path $bundle)) { throw "Missing $bundle. Copy the exported offline-bundle folder to this server." }
docker load -i $bundle
if ($LASTEXITCODE -ne 0) { throw "Docker image import failed." }
Write-Host "Images imported. Create .env from .env.example, set private secrets, then run ./scripts/start-windows.ps1."
