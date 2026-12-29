param(
  [Parameter(Mandatory = $true)]
  [string]$DumpFile,
  [Parameter(Mandatory = $true)]
  [string]$MediaFolder,
  [string]$Confirmation,
  [switch]$SimulateFailureAfterDatabaseRestore
)

$ErrorActionPreference = "Stop"
if ($SimulateFailureAfterDatabaseRestore -and $env:CI -ne "true") {
  throw "Failure simulation is restricted to CI environments."
}
Set-Location (Split-Path $PSScriptRoot -Parent)
. (Join-Path $PSScriptRoot "backup-restore-lock.ps1")
$operationLock = Enter-AhtRmsBackupRestoreLock

try {
if (-not (Test-Path -LiteralPath $DumpFile -PathType Leaf)) { throw "Database dump file was not found: $DumpFile" }
if (-not (Test-Path -LiteralPath $MediaFolder -PathType Container)) { throw "Media backup folder was not found: $MediaFolder" }
if (-not (Test-Path ".env" -PathType Leaf)) { throw "Missing .env file." }

$values = @{}
Get-Content ".env" | ForEach-Object {
  if ($_ -match '^\s*([^#=]+)\s*=\s*(.*)\s*$') { $values[$matches[1].Trim()] = $matches[2].Trim() }
}
$db = if ($values.POSTGRES_DB) { $values.POSTGRES_DB } else { "aht_rms" }
$user = if ($values.POSTGRES_USER) { $values.POSTGRES_USER } else { "aht_rms" }
$port = 8080
if ($values.APP_PORT -match '^[0-9]+$') { $port = [int]$values.APP_PORT }
if ($port -lt 1 -or $port -gt 65535) { throw "APP_PORT must be between 1 and 65535." }
if ($db -notmatch '^[A-Za-z_][A-Za-z0-9_]{0,62}$' -or $db -in @("postgres", "template0", "template1")) {
  throw "POSTGRES_DB must be a valid application database identifier, not a PostgreSQL system database."
}
if ($user -notmatch '^[A-Za-z_][A-Za-z0-9_]{0,62}$') {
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
$actualMediaCount = @(Get-ChildItem -LiteralPath $mediaPath -File -Recurse -Force -ErrorAction SilentlyContinue).Count
if ($actualMediaCount -ne [int]$manifest.media_file_count) { throw "Media file count does not match its backup manifest. Restore refused." }
$legacyMedia = [int]$manifest.media_integrity_version -ne 1
if (-not $legacyMedia) {
  $expected = @{}
  foreach ($entry in @($manifest.media_files)) { if ($null -ne $entry) { $expected[[string]$entry.path] = $entry } }
  if ($expected.Count -ne $actualMediaCount) { throw "Media inventory count mismatch. Restore refused." }
  $mediaRoot = $mediaPath.TrimEnd([char]92, '/')
  foreach ($file in @(Get-ChildItem -LiteralPath $mediaRoot -File -Recurse -Force)) {
    $relative = $file.FullName.Substring($mediaRoot.Length).TrimStart([char]92, '/').Replace('\', '/')
    if (-not $expected.ContainsKey($relative)) { throw "Unexpected media file: $relative. Restore refused." }
    $entry = $expected[$relative]
    if ($file.Length -ne [long]$entry.size -or (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -cne [string]$entry.sha256) { throw "Media SHA-256 or size mismatch: $relative. Restore refused." }
  }
} else {
  Write-Warning "Legacy backup: media integrity can only be checked by file count, not by content hash."
}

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
$requiredConfirmation = if ($legacyMedia) { "RESTORE LEGACY" } else { "RESTORE" }
if (-not $PSBoundParameters.ContainsKey("Confirmation")) { $Confirmation = Read-Host "Type $requiredConfirmation to continue" }
$confirmation = $Confirmation
if ($confirmation -cne $requiredConfirmation) {
  docker compose exec -T db sh -c "rm -f /tmp/aht-rms-restore.dump" | Out-Null
  throw "Restore cancelled. Current application data was not changed."
}

# Take a verified rollback snapshot of the current installation before replacing anything.
Write-Host "Creating an automatic safety backup of the current installation before restore..."
$backupRoot = if ($env:AHT_RMS_BACKUP_ROOT -and $env:AHT_RMS_BACKUP_ROOT.Trim()) {
  [Environment]::ExpandEnvironmentVariables($env:AHT_RMS_BACKUP_ROOT.Trim())
} else {
  "E:\المرتجعات\AHT-RMS-BACKUP"
}
$existingDumps = @{}
if (Test-Path -LiteralPath $backupRoot -PathType Container) {
  Get-ChildItem -LiteralPath $backupRoot -Filter "aht-rms-*.dump" -File | ForEach-Object { $existingDumps[$_.FullName] = $true }
}
& (Join-Path $PSScriptRoot "backup-windows.ps1") -LockAlreadyHeld
if ($LASTEXITCODE -ne 0) { throw "Safety backup failed. Restore was not started." }
$safetyDump = Get-ChildItem -LiteralPath $backupRoot -Filter "aht-rms-*.dump" -File |
  Where-Object { -not $existingDumps.ContainsKey($_.FullName) } |
  Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
if ($null -eq $safetyDump) { throw "Safety backup did not produce a new database dump. Restore was not started." }
if ($safetyDump.Name -notmatch '^aht-rms-(\d{8}-\d{6}-\d{3})\.dump$') { throw "Safety backup filename is invalid. Restore was not started." }
$safetyTimestamp = $matches[1]
$safetyMedia = Join-Path $backupRoot "media-$safetyTimestamp"
$safetyManifest = Join-Path $backupRoot "manifest-$safetyTimestamp.json"
if (-not (Test-Path -LiteralPath $safetyMedia -PathType Container) -or -not (Test-Path -LiteralPath $safetyManifest -PathType Leaf)) {
  throw "Safety backup is incomplete (database, media, and manifest are required). Restore was not started."
}
$safetyInfo = Get-Content -LiteralPath $safetyManifest -Raw | ConvertFrom-Json
if ([string]$safetyInfo.database -cne $db -or
    (Get-FileHash -LiteralPath $safetyDump.FullName -Algorithm SHA256).Hash -cne [string]$safetyInfo.database_dump_sha256) {
  throw "Safety backup verification failed. Restore was not started."
}
Write-Host "Verified automatic safety snapshot: $($safetyDump.FullName)"

function Restore-LocalSnapshot {
  param([string]$SnapshotDump, [string]$SnapshotMedia)
  docker compose exec -T db psql -U $user -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS $db WITH (FORCE);"
  if ($LASTEXITCODE -ne 0) { throw "Rollback could not drop the partially restored database." }
  docker compose exec -T db psql -U $user -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE $db OWNER $user;"
  if ($LASTEXITCODE -ne 0) { throw "Rollback could not recreate the original database." }
  docker compose cp $SnapshotDump "db:/tmp/aht-rms-rollback.dump"
  if ($LASTEXITCODE -ne 0) { throw "Rollback could not copy the safety database dump." }
  docker compose exec -T db pg_restore --single-transaction --exit-on-error --no-owner --no-privileges -U $user -d $db /tmp/aht-rms-rollback.dump
  if ($LASTEXITCODE -ne 0) { throw "Rollback database restore failed." }
  docker compose start backend
  if ($LASTEXITCODE -ne 0) { throw "Rollback could not start backend to restore media." }
  docker compose exec -T -u root backend sh -c "mkdir -p /app/media && find /app/media -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +"
  if ($LASTEXITCODE -ne 0) { throw "Rollback could not clear partially restored media." }
  docker compose cp "$SnapshotMedia/." "backend:/app/media/"
  if ($LASTEXITCODE -ne 0) { throw "Rollback could not restore the original media files." }
  docker compose start frontend
  if ($LASTEXITCODE -ne 0) { throw "Rollback could not start frontend." }
  $rollbackDeadline = (Get-Date).AddSeconds(90)
  $rollbackHealthy = $false
  while ((Get-Date) -lt $rollbackDeadline) {
    try {
      $rollbackResponse = Invoke-WebRequest -UseBasicParsing -Uri $healthUrl -TimeoutSec 4
      if ($rollbackResponse.StatusCode -eq 200) { $rollbackHealthy = $true; break }
    } catch { Start-Sleep -Seconds 3 }
  }
  if (-not $rollbackHealthy) { throw "Rollback restored database and media but the health check did not pass." }
}

$healthUrl = "http://localhost:$port/api/health/"
$destructiveStarted = $false
try {
  # Stop all application traffic before replacing the database. Keep the DB service up.
  docker compose stop frontend backend
  if ($LASTEXITCODE -ne 0) { throw "Could not stop the application services safely." }

  # From this point every failure triggers restoration of the verified safety snapshot.
  $destructiveStarted = $true
  docker compose exec -T db psql -U $user -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS $db WITH (FORCE);"
  if ($LASTEXITCODE -ne 0) { throw "Could not remove the current database." }
  docker compose exec -T db psql -U $user -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE $db OWNER $user;"
  if ($LASTEXITCODE -ne 0) { throw "Could not recreate the application database." }
  docker compose exec -T db pg_restore --single-transaction --exit-on-error --no-owner --no-privileges -U $user -d $db /tmp/aht-rms-restore.dump
  if ($LASTEXITCODE -ne 0) { throw "Database restore failed." }
  if ($SimulateFailureAfterDatabaseRestore) { throw "CI-injected failure after database restore, before media replacement." }

  # Start backend so its named media volume can be updated through docker compose cp.
  docker compose start backend
  if ($LASTEXITCODE -ne 0) { throw "Backend did not start after database restore." }
  docker compose exec -T -u root backend sh -c "mkdir -p /app/media && find /app/media -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +"
  if ($LASTEXITCODE -ne 0) { throw "Could not clear the media volume." }
  docker compose cp "$mediaPath/." "backend:/app/media/"
  if ($LASTEXITCODE -ne 0) { throw "Media restore failed." }

  docker compose start frontend
  if ($LASTEXITCODE -ne 0) { throw "Frontend did not start after restore." }
  $healthUrl = "http://localhost:$port/api/health/"
  $deadline = (Get-Date).AddSeconds(90)
  $healthy = $false
  while ((Get-Date) -lt $deadline) {
    try {
      $response = Invoke-WebRequest -UseBasicParsing -Uri $healthUrl -TimeoutSec 4
      if ($response.StatusCode -eq 200) { $healthy = $true; break }
    } catch { Start-Sleep -Seconds 3 }
  }
  if (-not $healthy) { throw "Restore commands completed, but the health check failed." }
}
catch {
  $restoreError = $_
  Write-Warning "Selected restore failed: $($restoreError.Exception.Message)"
  if ($destructiveStarted) {
    Write-Warning "Starting automatic rollback from the verified safety snapshot..."
    try {
      Restore-LocalSnapshot -SnapshotDump $safetyDump.FullName -SnapshotMedia $safetyMedia
      throw "Selected restore failed, but automatic rollback succeeded. Original data and media were restored; application health check passed. Cause: $($restoreError.Exception.Message)"
    }
    catch {
      if ($_.Exception.Message -like "Selected restore failed, but automatic rollback succeeded.*") { throw }
      $rollbackError = $_
      throw "CRITICAL: selected restore failed ($($restoreError.Exception.Message)); automatic rollback also failed ($($rollbackError.Exception.Message)). Application services may be stopped. Do not use the system. Safety backup retained at '$($safetyDump.FullName)' with media '$safetyMedia'."
    }
  } else {
    # No database or media was changed; make a best effort to return services to their prior state.
    docker compose start backend frontend
    if ($LASTEXITCODE -ne 0) {
      throw "Restore failed before destructive changes ($($restoreError.Exception.Message)); application services could not all be restarted. No database/media rollback was needed."
    }
    throw $restoreError
  }
}

docker compose exec -T db sh -c "rm -f /tmp/aht-rms-restore.dump" | Out-Null
Write-Host "Database and media restore completed and the health check passed."
Write-Host "Verify login, return history, attachments, customer/supplier balances, and stock balances before returning the system to service."
}
finally {
  if ($null -ne $operationLock) {
    Exit-AhtRmsBackupRestoreLock -Mutex $operationLock
  }
}
