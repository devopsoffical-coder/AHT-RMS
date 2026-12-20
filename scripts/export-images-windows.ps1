$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path ".env")) {
  Copy-Item ".env.example" ".env"
  Write-Warning "A private .env was created. The export does not copy it; configure secrets separately on the target server."
}
$bundle = "offline-bundle"
if (Test-Path $bundle) { Remove-Item $bundle -Recurse -Force }
New-Item -ItemType Directory -Force -Path $bundle | Out-Null

docker compose build
if ($LASTEXITCODE -ne 0) { throw "Application image build failed. Run this script on a connected build machine." }
docker pull postgres:16-alpine
if ($LASTEXITCODE -ne 0) { throw "Could not obtain the PostgreSQL image." }
docker save -o "$bundle/aht-rms-images.tar" aht-rms-backend:offline aht-rms-frontend:offline postgres:16-alpine
if ($LASTEXITCODE -ne 0) { throw "Docker image export failed." }

# Include runtime source and operator material, but never copy the real .env.
foreach ($entry in @("backend", "frontend", "database", "scripts", "docs")) {
  Copy-Item $entry -Destination "$bundle/$entry" -Recurse -Force
}
Copy-Item "docker-compose.yml" "$bundle/docker-compose.yml" -Force
Copy-Item ".env.example" "$bundle/.env.example" -Force
Copy-Item "README.md" "$bundle/README.md" -Force

# Remove build/test caches from the transferable source tree; runtime images already contain built assets.
$generatedDirs = @(Get-ChildItem -LiteralPath $bundle -Directory -Recurse -Force |
  Where-Object { $_.Name -in @("node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".git") } |
  Sort-Object { $_.FullName.Length } -Descending)
foreach ($directory in $generatedDirs) {
  if (Test-Path -LiteralPath $directory.FullName) {
    Remove-Item -LiteralPath $directory.FullName -Recurse -Force
  }
}
Get-ChildItem -LiteralPath $bundle -File -Recurse -Force -Filter "*.pyc" | Remove-Item -Force

if (-not (Test-Path -LiteralPath "$bundle/.env.example" -PathType Leaf)) {
  throw "Offline bundle is missing .env.example."
}
if (Test-Path -LiteralPath "$bundle/.env") {
  throw "A real .env file must never be included in the offline bundle."
}
if ((Get-Item -LiteralPath "$bundle/aht-rms-images.tar").Length -le 0) {
  throw "Offline Docker image archive is missing or empty."
}

$manifest = @(
  "AHT RMS offline bundle",
  "Created: $(Get-Date -Format o)",
  "Images: aht-rms-backend:offline, aht-rms-frontend:offline, postgres:16-alpine",
  "This bundle intentionally contains no .env secrets, database volume, or uploaded business files.",
  "Run scripts/import-images-windows.ps1, create .env from .env.example and configure it, then run scripts/start-windows.ps1."
)
Set-Content -Path "$bundle/BUNDLE-README.txt" -Value $manifest -Encoding UTF8
Write-Host "Offline bundle created at $bundle. Copy this entire folder to the offline Windows server."
