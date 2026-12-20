$ErrorActionPreference = "Stop"
$bundle = Join-Path $PSScriptRoot "..\aht-rms-images.tar"
if (-not (Test-Path -LiteralPath $bundle -PathType Leaf)) {
  throw "Missing image archive at $bundle. Run this script from the copied offline bundle."
}
docker load -i $bundle
if ($LASTEXITCODE -ne 0) { throw "Docker image import failed." }
Write-Host "Images imported. From the bundle root, create .env from .env.example, set private secrets and the server LAN IP in DJANGO_ALLOWED_HOSTS, then run ./scripts/start-windows.ps1."
