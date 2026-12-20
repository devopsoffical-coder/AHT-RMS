param(
  [Parameter(Mandatory = $true)]
  [string]$DumpFile,
  [Parameter(Mandatory = $true)]
  [string]$MediaFolder
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path -LiteralPath $DumpFile -PathType Leaf)) { throw "Database dump file was not found: $DumpFile" }
if (-not (Test-Path -LiteralPath $MediaFolder -PathType Container)) { throw "Media backup folder was not found: $MediaFolder" }
if (-not (Test-Path ".env" -PathType Leaf)) { throw "Missing .env file." }

$values = @{}
Get-Content ".env" | ForEach-Object {
  if ($_ -match '^\s*([^#=]+)\s*=\s*(.*)\s*$') { $values[$matches[1].Trim()] = $matches[2].Trim() }
}
$db = if ($values.POSTGRES_DB) { $values.POSTGRES_DB } else { "aht_rms" }
$user = if ($values.POSTGRES_USER) { $values.POSTGRES_USER } else { "aht_rms" }
$port = if ($values.APP_PORT -match '^[0-9]+

$dumpPath = (Resolve-Path -LiteralPath $DumpFile).Path
$mediaPath = (Resolve-Path -LiteralPath $MediaFolder).Path
$dumpLeaf = Split-Path $dumpPath -Leaf
if ($dumpLeaf -notmatch '^aht-rms-(\d{8}-\d{6}-\d{3})\.dump$') {
  throw "Unsupported backup filename. Use a backup created by the current backup script."
}
$timestamp = $matches[1]
if ((Split-Path $mediaPath -Leaf) -cne "media-$timestamp") {
  throw "The media folder timestamp does not match the database dump."
}
$manifestPath = Join-Path (Split-Path $dumpPath -Parent) "manifest-$timestamp.json"
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "Matching backup manifest is missing: $manifestPath" }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ([string]$manifest.database -cne $db) { throw "Backup database '$($manifest.database)' does not match configured database '$db'." }
$actualHash = (Get-FileHash -LiteralPath $dumpPath -Algorithm SHA256).Hash
if ($actualHash -cne [string]$manifest.database_dump_sha256) { throw "Database dump SHA-256 does not match its backup manifest. Restore refused." }
$actualMediaCount = @(Get-ChildItem -LiteralPath $mediaPath -File -Recurse -Force -ErrorAction SilentlyContinue).Count
if ($actualMediaCount -ne [int]$manifest.media_file_count) { throw "Media file count does not match its backup manifest. Restore refused." }

$running = @(docker compose ps --services --status running)
if ($LASTEXITCODE -ne 0 -or $running -notcontains "db") { throw "Start the AHT RMS database before restoring." }
docker compose exec -T db pg_isready -U $user -d $db
if ($LASTEXITCODE -ne 0) { throw "Database container is not ready." }

# Copy and inspect the archive before any destructive operation.
docker compose cp $dumpPath "db:/tmp/aht-rms-restore.dump"
if ($LASTEXITCODE -ne 0) { throw "Could not copy the database dump into PostgreSQL container." }
docker compose exec -T db pg_restore --list /tmp/aht-rms-restore.dump | Out-Null
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL could not read the dump archive. Current data has not been changed." }

Write-Host "Backup preflight passed: database=$db; SHA-256=$actualHash; media files=$actualMediaCount"
Write-Warning "RESTORE IS DESTRUCTIVE: the current database will be replaced and the media volume will be cleared."
$confirmation = Read-Host "Type RESTORE to continue"
if ($confirmation -cne "RESTORE") {
  docker compose exec -T db sh -c "rm -f /tmp/aht-rms-restore.dump" | Out-Null
  throw "Restore cancelled. Current application data was not changed."
}

# Take a verified rollback snapshot of the current database and media before replacing anything.
Write-Host "Creating an automatic safety backup of the current installation before restore..."
& (Join-Path $PSScriptRoot "backup-windows.ps1")
if ($LASTEXITCODE -ne 0) { throw "Safety backup failed. Restore was not started." }

# Stop all application traffic before replacing the database. Keep the DB service up.
docker compose stop frontend backend
if ($LASTEXITCODE -ne 0) { throw "Could not stop the application services safely. Current data has not been restored." }

docker compose exec -T db psql -U $user -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS `"$db`" WITH (FORCE);"
if ($LASTEXITCODE -ne 0) { throw "Could not remove the current database. Application services remain stopped; current data is protected by the safety backup." }
docker compose exec -T db psql -U $user -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE `"$db`" OWNER `"$user`";"
if ($LASTEXITCODE -ne 0) { throw "Could not recreate the application database. Application services remain stopped; restore from the automatic safety backup if needed." }
docker compose exec -T db pg_restore --single-transaction --exit-on-error --no-owner --no-privileges -U $user -d $db /tmp/aht-rms-restore.dump
if ($LASTEXITCODE -ne 0) { throw "Database restore failed. Application services remain stopped; restore from the automatic safety backup if needed." }

# Use a one-off container on the same named volume to clear stale media files.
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
  } catch { Start-Sleep -Seconds 3 }
}
if (-not $healthy) {
  docker compose ps
  docker compose logs --tail 80 backend
  throw "Restore commands completed, but the health check failed. Verify the database and media before use."
}

docker compose exec -T db sh -c "rm -f /tmp/aht-rms-restore.dump" | Out-Null
Write-Host "Database and media restore completed and the health check passed."
Write-Host "Verify login, return history, attachments, customer/supplier balances, and stock balances before returning the system to service."
) { [int]$values.APP_PORT } else { 8080 }
if ($db -notmatch '^[A-Za-z_][A-Za-z0-9_]{0,62}

$dumpPath = (Resolve-Path -LiteralPath $DumpFile).Path
$mediaPath = (Resolve-Path -LiteralPath $MediaFolder).Path
$dumpLeaf = Split-Path $dumpPath -Leaf
if ($dumpLeaf -notmatch '^aht-rms-(\d{8}-\d{6}-\d{3})\.dump$') {
  throw "Unsupported backup filename. Use a backup created by the current backup script."
}
$timestamp = $matches[1]
if ((Split-Path $mediaPath -Leaf) -cne "media-$timestamp") {
  throw "The media folder timestamp does not match the database dump."
}
$manifestPath = Join-Path (Split-Path $dumpPath -Parent) "manifest-$timestamp.json"
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "Matching backup manifest is missing: $manifestPath" }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ([string]$manifest.database -cne $db) { throw "Backup database '$($manifest.database)' does not match configured database '$db'." }
$actualHash = (Get-FileHash -LiteralPath $dumpPath -Algorithm SHA256).Hash
if ($actualHash -cne [string]$manifest.database_dump_sha256) { throw "Database dump SHA-256 does not match its backup manifest. Restore refused." }
$actualMediaCount = @(Get-ChildItem -LiteralPath $mediaPath -File -Recurse -ErrorAction SilentlyContinue).Count
if ($actualMediaCount -ne [int]$manifest.media_file_count) { throw "Media file count does not match its backup manifest. Restore refused." }

$running = @(docker compose ps --services --status running)
if ($LASTEXITCODE -ne 0 -or $running -notcontains "db") { throw "Start the AHT RMS database before restoring." }
docker compose exec -T db pg_isready -U $user -d $db
if ($LASTEXITCODE -ne 0) { throw "Database container is not ready." }

# Copy and inspect the archive before any destructive operation.
docker compose cp $dumpPath "db:/tmp/aht-rms-restore.dump"
if ($LASTEXITCODE -ne 0) { throw "Could not copy the database dump into PostgreSQL container." }
docker compose exec -T db pg_restore --list /tmp/aht-rms-restore.dump | Out-Null
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL could not read the dump archive. Current data has not been changed." }

Write-Host "Backup preflight passed: database=$db; SHA-256=$actualHash; media files=$actualMediaCount"
Write-Warning "RESTORE IS DESTRUCTIVE: the current database will be replaced and the media volume will be cleared."
$confirmation = Read-Host "Type RESTORE to continue"
if ($confirmation -cne "RESTORE") {
  docker compose exec -T db sh -c "rm -f /tmp/aht-rms-restore.dump" | Out-Null
  throw "Restore cancelled. Current application data was not changed."
}

# Take a verified rollback snapshot of the current database and media before replacing anything.
Write-Host "Creating an automatic safety backup of the current installation before restore..."
& (Join-Path $PSScriptRoot "backup-windows.ps1")
if ($LASTEXITCODE -ne 0) { throw "Safety backup failed. Restore was not started." }

# Stop all application traffic before replacing the database. Keep the DB service up.
docker compose stop frontend backend
if ($LASTEXITCODE -ne 0) { throw "Could not stop the application services safely. Current data has not been restored." }

docker compose exec -T db pg_restore --clean --if-exists --no-owner --no-privileges -U $user -d $db /tmp/aht-rms-restore.dump
if ($LASTEXITCODE -ne 0) { throw "Database restore failed. Application services remain stopped; review PostgreSQL output and recover before restarting." }

# Use a one-off container on the same named volume to clear stale media files.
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
  } catch { Start-Sleep -Seconds 3 }
}
if (-not $healthy) {
  docker compose ps
  docker compose logs --tail 80 backend
  throw "Restore commands completed, but the health check failed. Verify the database and media before use."
}

docker compose exec -T db sh -c "rm -f /tmp/aht-rms-restore.dump" | Out-Null
Write-Host "Database and media restore completed and the health check passed."
Write-Host "Verify login, return history, attachments, customer/supplier balances, and stock balances before returning the system to service."
 -or $db -in @("postgres", "template0", "template1")) {
  throw "POSTGRES_DB must be a valid application database identifier, not a PostgreSQL system database."
}
if ($user -notmatch '^[A-Za-z_][A-Za-z0-9_]{0,62}

$dumpPath = (Resolve-Path -LiteralPath $DumpFile).Path
$mediaPath = (Resolve-Path -LiteralPath $MediaFolder).Path
$dumpLeaf = Split-Path $dumpPath -Leaf
if ($dumpLeaf -notmatch '^aht-rms-(\d{8}-\d{6}-\d{3})\.dump$') {
  throw "Unsupported backup filename. Use a backup created by the current backup script."
}
$timestamp = $matches[1]
if ((Split-Path $mediaPath -Leaf) -cne "media-$timestamp") {
  throw "The media folder timestamp does not match the database dump."
}
$manifestPath = Join-Path (Split-Path $dumpPath -Parent) "manifest-$timestamp.json"
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "Matching backup manifest is missing: $manifestPath" }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ([string]$manifest.database -cne $db) { throw "Backup database '$($manifest.database)' does not match configured database '$db'." }
$actualHash = (Get-FileHash -LiteralPath $dumpPath -Algorithm SHA256).Hash
if ($actualHash -cne [string]$manifest.database_dump_sha256) { throw "Database dump SHA-256 does not match its backup manifest. Restore refused." }
$actualMediaCount = @(Get-ChildItem -LiteralPath $mediaPath -File -Recurse -ErrorAction SilentlyContinue).Count
if ($actualMediaCount -ne [int]$manifest.media_file_count) { throw "Media file count does not match its backup manifest. Restore refused." }

$running = @(docker compose ps --services --status running)
if ($LASTEXITCODE -ne 0 -or $running -notcontains "db") { throw "Start the AHT RMS database before restoring." }
docker compose exec -T db pg_isready -U $user -d $db
if ($LASTEXITCODE -ne 0) { throw "Database container is not ready." }

# Copy and inspect the archive before any destructive operation.
docker compose cp $dumpPath "db:/tmp/aht-rms-restore.dump"
if ($LASTEXITCODE -ne 0) { throw "Could not copy the database dump into PostgreSQL container." }
docker compose exec -T db pg_restore --list /tmp/aht-rms-restore.dump | Out-Null
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL could not read the dump archive. Current data has not been changed." }

Write-Host "Backup preflight passed: database=$db; SHA-256=$actualHash; media files=$actualMediaCount"
Write-Warning "RESTORE IS DESTRUCTIVE: the current database will be replaced and the media volume will be cleared."
$confirmation = Read-Host "Type RESTORE to continue"
if ($confirmation -cne "RESTORE") {
  docker compose exec -T db sh -c "rm -f /tmp/aht-rms-restore.dump" | Out-Null
  throw "Restore cancelled. Current application data was not changed."
}

# Take a verified rollback snapshot of the current database and media before replacing anything.
Write-Host "Creating an automatic safety backup of the current installation before restore..."
& (Join-Path $PSScriptRoot "backup-windows.ps1")
if ($LASTEXITCODE -ne 0) { throw "Safety backup failed. Restore was not started." }

# Stop all application traffic before replacing the database. Keep the DB service up.
docker compose stop frontend backend
if ($LASTEXITCODE -ne 0) { throw "Could not stop the application services safely. Current data has not been restored." }

docker compose exec -T db pg_restore --clean --if-exists --no-owner --no-privileges -U $user -d $db /tmp/aht-rms-restore.dump
if ($LASTEXITCODE -ne 0) { throw "Database restore failed. Application services remain stopped; review PostgreSQL output and recover before restarting." }

# Use a one-off container on the same named volume to clear stale media files.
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
  } catch { Start-Sleep -Seconds 3 }
}
if (-not $healthy) {
  docker compose ps
  docker compose logs --tail 80 backend
  throw "Restore commands completed, but the health check failed. Verify the database and media before use."
}

docker compose exec -T db sh -c "rm -f /tmp/aht-rms-restore.dump" | Out-Null
Write-Host "Database and media restore completed and the health check passed."
Write-Host "Verify login, return history, attachments, customer/supplier balances, and stock balances before returning the system to service."
) {
  throw "POSTGRES_USER must be a valid PostgreSQL role identifier."
}

$dumpPath = (Resolve-Path -LiteralPath $DumpFile).Path
$mediaPath = (Resolve-Path -LiteralPath $MediaFolder).Path
$dumpLeaf = Split-Path $dumpPath -Leaf
if ($dumpLeaf -notmatch '^aht-rms-(\d{8}-\d{6}-\d{3})\.dump$') {
  throw "Unsupported backup filename. Use a backup created by the current backup script."
}
$timestamp = $matches[1]
if ((Split-Path $mediaPath -Leaf) -cne "media-$timestamp") {
  throw "The media folder timestamp does not match the database dump."
}
$manifestPath = Join-Path (Split-Path $dumpPath -Parent) "manifest-$timestamp.json"
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "Matching backup manifest is missing: $manifestPath" }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ([string]$manifest.database -cne $db) { throw "Backup database '$($manifest.database)' does not match configured database '$db'." }
$actualHash = (Get-FileHash -LiteralPath $dumpPath -Algorithm SHA256).Hash
if ($actualHash -cne [string]$manifest.database_dump_sha256) { throw "Database dump SHA-256 does not match its backup manifest. Restore refused." }
$actualMediaCount = @(Get-ChildItem -LiteralPath $mediaPath -File -Recurse -ErrorAction SilentlyContinue).Count
if ($actualMediaCount -ne [int]$manifest.media_file_count) { throw "Media file count does not match its backup manifest. Restore refused." }

$running = @(docker compose ps --services --status running)
if ($LASTEXITCODE -ne 0 -or $running -notcontains "db") { throw "Start the AHT RMS database before restoring." }
docker compose exec -T db pg_isready -U $user -d $db
if ($LASTEXITCODE -ne 0) { throw "Database container is not ready." }

# Copy and inspect the archive before any destructive operation.
docker compose cp $dumpPath "db:/tmp/aht-rms-restore.dump"
if ($LASTEXITCODE -ne 0) { throw "Could not copy the database dump into PostgreSQL container." }
docker compose exec -T db pg_restore --list /tmp/aht-rms-restore.dump | Out-Null
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL could not read the dump archive. Current data has not been changed." }

Write-Host "Backup preflight passed: database=$db; SHA-256=$actualHash; media files=$actualMediaCount"
Write-Warning "RESTORE IS DESTRUCTIVE: the current database will be replaced and the media volume will be cleared."
$confirmation = Read-Host "Type RESTORE to continue"
if ($confirmation -cne "RESTORE") {
  docker compose exec -T db sh -c "rm -f /tmp/aht-rms-restore.dump" | Out-Null
  throw "Restore cancelled. Current application data was not changed."
}

# Take a verified rollback snapshot of the current database and media before replacing anything.
Write-Host "Creating an automatic safety backup of the current installation before restore..."
& (Join-Path $PSScriptRoot "backup-windows.ps1")
if ($LASTEXITCODE -ne 0) { throw "Safety backup failed. Restore was not started." }

# Stop all application traffic before replacing the database. Keep the DB service up.
docker compose stop frontend backend
if ($LASTEXITCODE -ne 0) { throw "Could not stop the application services safely. Current data has not been restored." }

docker compose exec -T db pg_restore --clean --if-exists --no-owner --no-privileges -U $user -d $db /tmp/aht-rms-restore.dump
if ($LASTEXITCODE -ne 0) { throw "Database restore failed. Application services remain stopped; review PostgreSQL output and recover before restarting." }

# Use a one-off container on the same named volume to clear stale media files.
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
  } catch { Start-Sleep -Seconds 3 }
}
if (-not $healthy) {
  docker compose ps
  docker compose logs --tail 80 backend
  throw "Restore commands completed, but the health check failed. Verify the database and media before use."
}

docker compose exec -T db sh -c "rm -f /tmp/aht-rms-restore.dump" | Out-Null
Write-Host "Database and media restore completed and the health check passed."
Write-Host "Verify login, return history, attachments, customer/supplier balances, and stock balances before returning the system to service."
