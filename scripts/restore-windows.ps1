param(
  [Parameter(Mandatory = $true)]
  [string]$DumpFile,
  [Parameter(Mandatory = $true)]
  [string]$MediaFolder
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $DumpFile -PathType Leaf)) {
  throw "Database dump file was not found: $DumpFile"
}
if (-not (Test-Path -LiteralPath $MediaFolder -PathType Container)) {
  throw "Media backup folder was not found: $MediaFolder"
}
if (-not (Test-Path ".env")) { throw "Missing .env file." }

$values = @{}
Get-Content ".env" | ForEach-Object {
  if ($_ -match '^\s*([^#=]+)\s*=\s*(.*)\s*$') { $values[$matches[1]] = $matches[2] }
}
$db = if ($values.POSTGRES_DB) { $values.POSTGRES_DB } else { "aht_rms" }
$user = if ($values.POSTGRES_USER) { $values.POSTGRES_USER } else { "aht_rms" }
$port = if ($values.APP_PORT) { [int]$values.APP_PORT } else { 8080 }

Write-Warning "RESTORE IS DESTRUCTIVE: the current database will be replaced and /app/media will be cleared."
$confirmation = Read-Host "Type RESTORE to continue"
if ($confirmation -cne "RESTORE") { throw "Restore cancelled." }

docker compose exec -T db pg_isready -U $user -d $db
if ($LASTEXITCODE -ne 0) { throw "Database container is not ready. Start the application first." }

$dumpPath = (Resolve-Path -LiteralPath $DumpFile).Path
$mediaPath = (Resolve-Path -LiteralPath $MediaFolder).Path

# Stop all application traffic before replacing the database. Keep the DB service up.
docker compose stop frontend backend
if ($LASTEXITCODE -ne 0) { throw "Could not stop the application services safely." }

docker compose cp $dumpPath "db:/tmp/aht-rms-restore.dump"
if ($LASTEXITCODE -ne 0) { throw "Could not copy the database dump into PostgreSQL container." }

docker compose exec -T db pg_restore --clean --if-exists --no-owner --no-privileges -U $user -d $db /tmp/aht-rms-restore.dump
if ($LASTEXITCODE -ne 0) { throw "Database restore failed. Application services remain stopped; review PostgreSQL output and recover before restarting." }

# The backend container is stopped; use a one-off container on the same named volume to clear stale files.
docker compose run --rm --no-deps --entrypoint sh backend -c "mkdir -p /app/media && find /app/media -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +"
if ($LASTEXITCODE -ne 0) { throw "Could not clear the media volume safely. Application services remain stopped." }
docker compose cp "$mediaPath/." "backend:/app/media/"
if ($LASTEXITCODE -ne 0) { throw "Database restored, but media restore failed. Application services remain stopped; keep the backup and resolve the media copy before use." }

docker compose start backend
if ($LASTEXITCODE -ne 0) { throw "Database and media restored, but backend did not start. Review logs before restarting frontend." }
docker compose start frontend
if ($LASTEXITCODE -ne 0) { throw "Database and media restored, but frontend did not start. Review Docker Compose status." }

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
  throw "Restore commands completed, but the health check failed. Verify the database and media before use."
}

Write-Host "Database and media restore completed and the health check passed. Verify login, return history, attachments, and balances before returning the system to service."
