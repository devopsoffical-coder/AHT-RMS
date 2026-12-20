$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path ".env")) {
  Copy-Item ".env.example" ".env"
  throw "Created .env from .env.example. Edit DJANGO_SECRET_KEY, POSTGRES_PASSWORD, and DJANGO_ALLOWED_HOSTS, then run this script again."
}
$settings = @{}
Get-Content ".env" | ForEach-Object {
  if ($_ -match '^\s*([^#=]+)\s*=\s*(.*)\s*$') {
    $settings[$matches[1].Trim()] = $matches[2].Trim()
  }
}
$secret = [string]$settings["DJANGO_SECRET_KEY"]
$password = [string]$settings["POSTGRES_PASSWORD"]
$hosts = [string]$settings["DJANGO_ALLOWED_HOSTS"]
if ($secret.Length -lt 50 -or $secret.StartsWith("CHANGE_ME")) {
  throw "Set DJANGO_SECRET_KEY to a unique random secret of at least 50 characters in .env."
}
if ($password.Length -lt 20 -or $password.StartsWith("CHANGE_ME")) {
  throw "Set POSTGRES_PASSWORD to a unique password of at least 20 characters in .env."
}
if ([string]::IsNullOrWhiteSpace($hosts) -or $hosts -eq "*" -or $hosts.Split(",") -contains "*") {
  throw "Set DJANGO_ALLOWED_HOSTS to explicit values such as localhost,127.0.0.1,192.168.1.10. Do not use *."
}

docker compose up -d
if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed to start. On a new offline server, import the image bundle first." }
$port = 8080
if ($settings["APP_PORT"] -match '^[0-9]+$') { $port = [int]$settings["APP_PORT"] }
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
