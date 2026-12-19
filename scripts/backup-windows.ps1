$ErrorActionPreference = "Stop"
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
New-Item -ItemType Directory -Force -Path "backups" | Out-Null
$envFile = ".env"
if (-not (Test-Path $envFile)) { throw "Missing .env file." }
$values = @{}
Get-Content $envFile | ForEach-Object {
  if ($_ -match '^\s*([^#=]+)\s*=\s*(.*)\s*$') { $values[$matches[1]] = $matches[2] }
}
$db = if ($values.POSTGRES_DB) { $values.POSTGRES_DB } else { "aht_rms" }
$user = if ($values.POSTGRES_USER) { $values.POSTGRES_USER } else { "aht_rms" }
docker compose exec -T db pg_dump -U $user -d $db -Fc | Set-Content -Encoding Byte "backups/db-$timestamp.dump"
if ($LASTEXITCODE -ne 0) { throw "Database backup failed." }
docker compose cp backend:/app/media "backups/media-$timestamp"
Write-Host "Backup created under backups/. Keep a second copy on a separate disk."
