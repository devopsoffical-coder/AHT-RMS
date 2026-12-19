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
$dumpName = "aht-rms-$timestamp.dump"
docker compose exec -T db sh -c "pg_dump -U '$user' -d '$db' -Fc -f '/tmp/$dumpName'"
if ($LASTEXITCODE -ne 0) { throw "Database backup failed." }
docker compose cp "db:/tmp/$dumpName" "backups/$dumpName"
if ($LASTEXITCODE -ne 0) { throw "Could not copy the database dump from PostgreSQL container." }
docker compose exec -T backend mkdir -p /app/media
if ($LASTEXITCODE -ne 0) { throw "Could not access the attachment directory." }
docker compose cp backend:/app/media "backups/media-$timestamp"
if ($LASTEXITCODE -ne 0) { throw "Attachment backup failed." }
Write-Host "Backup created under backups/. Verify it and keep a second copy on a separate disk."
