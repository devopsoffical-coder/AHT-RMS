$ErrorActionPreference = "Stop"
if (-not (Test-Path ".env")) {
  Copy-Item ".env.example" ".env"
  Write-Host "Created .env. Edit the database password and Django secret before production use."
}
docker compose up -d
if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed to start. On a new offline server, import the image bundle first." }

$port = 8080
Get-Content ".env" | ForEach-Object {
  if ($_ -match '^\s*APP_PORT\s*=\s*(\d+)\s*
) { $port = [int]$matches[1] }
}
$healthUrl = "http://localhost:$port/api/health/"
$deadline = (Get-Date).AddSeconds(90)
$healthy = $false
while ((Get-Date) -lt $deadline) {
  try {
    $response = Invoke-WebRequest -UseBasicParsing -Uri $healthUrl -TimeoutSec 4
    if ($response.StatusCode -eq 200) { $healthy = $true; break }
  } catch {
    Start-Sleep -Seconds 3
  }
}
if (-not $healthy) {
  docker compose ps
  docker compose logs --tail 80 backend
  throw "AHT RMS did not become healthy within 90 seconds. Review the logs above."
}
Write-Host "AHT RMS is healthy. Open http://localhost:$port or http://SERVER-IP:$port from a PC on the office LAN."
