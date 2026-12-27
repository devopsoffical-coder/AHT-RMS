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
$port = 8080
if ($values.APP_PORT -match '^[0-9]+$') { $port = [int]$values.APP_PORT }
if ($port -lt 1 -or $port -gt 65535) { throw "APP_PORT must be between 1 and 65535." }
if ($db -notmatch '^[A-Za-z_][A-Za-z0-9_]{0,62}$' -or $db -in @("postgres", "template0", "template1")) {
  throw "POSTGRES_DB must be a valid application database identifier, not a PostgreSQL system database."
}
if ($user -notmatch '^[A-Za-z_][A-Za-z0-9_]{0,62}
$dumpPath = (Resolve-Path -LiteralPath $DumpFile).Path
$mediaPath = (Resolve-Path -LiteralPath $MediaFolder).Path
$dumpLeaf = Split-Path $dumpPath -Leaf
if ($dumpLeaf -notmatch '^aht-rms-(\d{8}-\d{6}-\d{3}(?:-[0-9a-fA-F]{32})?)\.dump$') {
  throw "Unsupported backup filename. Use a backup created by the current backup script."
}
$timestamp = $matches[1]
if ((Split-Path $mediaPath -Leaf) -cne "media-$timestamp") {
  throw "The media folder timestamp does not match the database dump."
}
$manifestPath = Join-Path (Split-Path $dumpPath -Parent) "manifest-$timestamp.json"
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "Matching backup manifest is missing: $manifestPath" }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($null -eq $manifest -or [string]$manifest.database -cne $db) { throw "Backup database '$($manifest.database)' does not match configured database '$db'." }
if ([string]$manifest.database_dump -cne $dumpLeaf) { throw "Manifest database dump name does not match the selected dump file." }
if ([string]$manifest.media_folder -cne (Split-Path $mediaPath -Leaf)) { throw "Manifest media folder does not match the selected media folder." }

$actualHash = (Get-FileHash -LiteralPath $dumpPath -Algorithm SHA256).Hash
if ($actualHash -cne [string]$manifest.database_dump_sha256) { throw "Database dump SHA-256 does not match its backup manifest. Restore refused." }

# Reject reparse points so the restore cannot follow links outside the selected backup.
$mediaRootItem = Get-Item -LiteralPath $mediaPath -Force
if ($mediaRootItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
  throw "Media backup folder cannot be a symbolic link or reparse point."
}
$mediaEntries = @(Get-ChildItem -LiteralPath $mediaPath -Force -Recurse)
if (@($mediaEntries | Where-Object { $_.Attributes -band [System.IO.FileAttributes]::ReparsePoint }).Count -gt 0) {
  throw "Media backup contains a symbolic link or reparse point. Restore refused."
}
$actualMediaFiles = @($mediaEntries | Where-Object { -not $_.PSIsContainer })
$actualMediaCount = $actualMediaFiles.Count
if ($null -eq $manifest.media_file_count -or [long]$manifest.media_file_count -ne $actualMediaCount) {
  throw "Media file count does not match its backup manifest. Restore refused."
}

if ($null -eq $manifest.media_integrity_version -or [string]$manifest.media_integrity_version -eq '') {
  $legacyMedia = $true
} elseif ([string]$manifest.media_integrity_version -eq '1') {
  $legacyMedia = $false
} else {
  throw 'Unsupported media integrity version. Restore refused.'
}
if (-not $legacyMedia) {
  if ($null -eq $manifest.media_files) { throw "Media integrity inventory is missing. Restore refused." }
  $expected = @{}
  foreach ($entry in @($manifest.media_files)) {
    if ($null -eq $entry) { throw "Media inventory contains an invalid entry. Restore refused." }
    $entryPath = [string]$entry.path
    $parts = $entryPath.Split('/')
    if ([string]::IsNullOrWhiteSpace($entryPath) -or $entryPath.StartsWith('/') -or
        $entryPath.Contains('\') -or $entryPath.Contains(':') -or
        @($parts | Where-Object { $_ -in @('', '.', '..') -or $_.StartsWith('.rms-media-') }).Count -gt 0) {
      throw "Media inventory contains an unsafe path. Restore refused."
    }
    if ($null -eq $entry.size -or [long]$entry.size -lt 0 -or
        [string]$entry.sha256 -notmatch '^[a-fA-F0-9]{64}$') {
      throw "Media inventory contains invalid integrity metadata. Restore refused."
    }
    if ($expected.ContainsKey($entryPath)) { throw "Media inventory contains a duplicate path. Restore refused." }
    $expected[$entryPath] = $entry
  }
  if ($expected.Count -ne $actualMediaCount) { throw "Media inventory count mismatch. Restore refused." }
  $mediaRoot = $mediaPath.TrimEnd('\', '/')
  foreach ($file in $actualMediaFiles) {
    $relative = $file.FullName.Substring($mediaRoot.Length).TrimStart('\', '/').Replace('\', '/')
    if (-not $expected.ContainsKey($relative)) { throw "Unexpected media file: $relative. Restore refused." }
    $entry = $expected[$relative]
    if ($file.Length -ne [long]$entry.size -or (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ne [string]$entry.sha256) {
      throw "Media SHA-256 or size mismatch: $relative. Restore refused."
    }
  }
} else {
  Write-Warning "Legacy backup: media integrity can only be checked by file count, not by content hash."
}

$running = @(docker compose ps --services --status running)
if ($LASTEXITCODE -ne 0 -or $running -notcontains "db") { throw "Start the AHT RMS database before restoring." }
docker compose exec -T db pg_isready -U $user -d $db
if ($LASTEXITCODE -ne 0) { throw "Database container is not ready." }

# Hold an exclusive lock for the entire destructive workflow, including health verification.
# Keep the lock file in place; closing the handle releases the lock without a delete/recreate race.
$lockPath = Join-Path ([System.IO.Path]::GetTempPath()) "aht-rms-windows-restore.lock"
try {
  $restoreLock = [System.IO.File]::Open($lockPath, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
} catch {
  throw "Another Windows restore is running or the restore lock is unavailable. No data was changed."
}
try {

# Recheck after acquiring the lock; pre-lock service state may be stale.
$running = @(docker compose ps --services --status running)
if ($LASTEXITCODE -ne 0 -or $running -notcontains "db" -or $running -notcontains "backend") {
  throw "Database and backend must be running to create the mandatory safety backup. Start AHT RMS and retry; no data was changed."
}

# Use a private staging archive for this invocation; concurrent preflights must never overwrite each other.
$stagingDump = "/tmp/aht-rms-restore-$([guid]::NewGuid().ToString('N')).dump"

# Copy and inspect the archive before any destructive operation.
docker compose cp $dumpPath "db:$stagingDump"
if ($LASTEXITCODE -ne 0) { throw "Could not copy the database dump into PostgreSQL container." }
docker compose exec -T db pg_restore --list $stagingDump | Out-Null
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL could not read the dump archive. Current data has not been changed." }

Write-Host "Backup preflight passed: database=$db; SHA-256=$actualHash; media files=$actualMediaCount"
Write-Warning "RESTORE IS DESTRUCTIVE: the current database will be replaced and the media volume will be cleared."
$requiredConfirmation = if ($legacyMedia) { "RESTORE LEGACY" } else { "RESTORE" }
$confirmation = Read-Host "Type $requiredConfirmation to continue"
if ($confirmation -cne $requiredConfirmation) {
  docker compose exec -T db sh -c "rm -f '$stagingDump'" | Out-Null
  throw "Restore cancelled. Current application data was not changed."
}

# Record the target services before quiescing them. A successful safety backup keeps
# them stopped, preventing writes between the rollback snapshot and replacement.
$restoreServicesToStop = @("frontend", "backend") | Where-Object { $running -contains $_ }
Write-Host "Creating an automatic safety backup of the current installation before restore..."
$safety = & (Join-Path $PSScriptRoot "backup-windows.ps1") -PassThru -LeaveStopped -RestoreLock $restoreLock
if ($null -eq $safety -or -not (Test-Path -LiteralPath $safety.DumpFile -PathType Leaf) -or
    -not (Test-Path -LiteralPath $safety.MediaFolder -PathType Container) -or
    -not (Test-Path -LiteralPath $safety.ManifestFile -PathType Leaf)) {
  # No destructive operation has started. Resume the original services if the
  # safety snapshot's completion signal is missing or its artifacts are invalid.
  if ($restoreServicesToStop.Count -gt 0) {
    docker compose start @restoreServicesToStop
    if ($LASTEXITCODE -ne 0) { Write-Warning "Could not restart all application services. Inspect docker compose ps immediately." }
  }
  throw "Safety backup did not produce all required artifacts. Restore was not started."
}

# Verify the application is still quiesced before replacing the database.
if ($restoreServicesToStop.Count -gt 0) {
  docker compose stop @restoreServicesToStop
  if ($LASTEXITCODE -ne 0) {
    docker compose start @restoreServicesToStop
    if ($LASTEXITCODE -ne 0) {
      Write-Error "Restore could not stop all application services, and restarting the target services also failed. Inspect docker compose ps immediately."
    }
    throw "Could not stop the application services safely. A restart was attempted; current data has not been restored."
  }
}

# Recreate the database so objects created after the selected backup cannot survive restore.
"DROP DATABASE IF EXISTS $quotedDb WITH (FORCE);" | docker compose exec -T db psql -X -U $user -d postgres -v ON_ERROR_STOP=1
if ($LASTEXITCODE -ne 0) { throw "Could not remove the current database. Application services remain stopped; current data is protected by the safety backup." }
"CREATE DATABASE $quotedDb OWNER $quotedUser;" | docker compose exec -T db psql -X -U $user -d postgres -v ON_ERROR_STOP=1
if ($LASTEXITCODE -ne 0) { throw "Could not recreate the application database. Application services remain stopped; restore from the automatic safety backup if needed." }
docker compose exec -T db pg_restore --single-transaction --exit-on-error --no-owner --no-privileges -U $user -d $db $stagingDump
if ($LASTEXITCODE -ne 0) { throw "Database restore failed. Application services remain stopped; restore from the automatic safety backup if needed." }

# Restore media through an isolated one-off container. The API stays stopped
# until the entire volume copy succeeds; no client can observe mixed generations.
$mediaHelper = $null
try {
  $mediaHelper = (docker compose run -d --no-deps --user root --entrypoint tail backend -f /dev/null | Select-Object -Last 1).Trim()
  if ($LASTEXITCODE -ne 0 -or $mediaHelper -notmatch '^[a-f0-9]{64}$') {
    throw "Could not start isolated media restore helper. Application services remain stopped."
  }
  docker exec $mediaHelper sh -c "mkdir -p /app/media && find /app/media -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +"
  if ($LASTEXITCODE -ne 0) { throw "Could not clear media volume. Application services remain stopped." }
  docker cp "$mediaPath/." "${mediaHelper}:/app/media/"
  if ($LASTEXITCODE -ne 0) { throw "Media copy failed. Application services remain stopped; use the safety backup to recover." }
  # docker cp creates root-owned files. Restore ownership so the unprivileged API
  # can read, update and delete restored attachments.
  docker exec $mediaHelper sh -c "chown -R appuser:appuser /app/media"
  if ($LASTEXITCODE -ne 0) { throw "Could not restore media ownership. Application services remain stopped; use the safety backup to recover." }
} finally {
  if ($mediaHelper -match '^[a-f0-9]{64}$') {
    docker rm -f $mediaHelper 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Warning "Could not remove isolated media helper: $mediaHelper" }
  }
}
docker compose start backend
if ($LASTEXITCODE -ne 0) {
  docker compose stop frontend backend | Out-Null
  if ($LASTEXITCODE -ne 0) { Write-Warning "Could not stop all application services after backend startup failed. Inspect docker compose ps immediately." }
  throw "Database and media restored, but backend did not start. Application stop was attempted; review logs before use."
}

docker compose start frontend
if ($LASTEXITCODE -ne 0) {
  docker compose stop frontend backend | Out-Null
  if ($LASTEXITCODE -ne 0) { Write-Warning "Could not stop all application services after frontend startup failed. Inspect docker compose ps immediately." }
  throw "Database and media restored, but frontend did not start. Application stop was attempted; review Docker Compose status before use."
}

$healthUrl = "http://localhost:$port/api/health/"
$deadline = (Get-Date).AddSeconds(90)
$healthy = $false
while ((Get-Date) -lt $deadline) {
  try {
    $response = Invoke-WebRequest -UseBasicParsing -Uri $healthUrl -TimeoutSec 4
    if ($response.StatusCode -eq 200) {
      $health = $response.Content | ConvertFrom-Json
      if ($health.status -eq "ok" -and $health.database -eq "connected") { $healthy = $true; break }
    }
  } catch { }
  Start-Sleep -Seconds 3
}
if (-not $healthy) {
  docker compose stop frontend backend | Out-Null
  if ($LASTEXITCODE -ne 0) { Write-Warning "Could not stop all application services after failed health verification. Inspect docker compose ps immediately." }
  throw "Restore commands completed, but the health check failed. Application stop was attempted; verify database and media before use."
}

docker compose exec -T db sh -c "rm -f $stagingDump" | Out-Null
Write-Host "Database and media restore completed and the health check passed."
Write-Host "Verify login, return history, attachments, customer/supplier balances, and stock balances before returning the system to service."
} finally {
  try {
    if ($stagingDump) { docker compose exec -T db sh -c "rm -f $stagingDump" 2>$null }
  } catch { Write-Warning "Could not remove temporary restore archive: $($_.Exception.Message)" }
  if ($restoreLock) { $restoreLock.Dispose() }
}
) {
  throw "POSTGRES_USER must be a valid PostgreSQL identifier."
}
$quotedDb = '"' + $db + '"'
$quotedUser = '"' + $user + '"'

$dumpPath = (Resolve-Path -LiteralPath $DumpFile).Path
$mediaPath = (Resolve-Path -LiteralPath $MediaFolder).Path
$dumpLeaf = Split-Path $dumpPath -Leaf
if ($dumpLeaf -notmatch '^aht-rms-(\d{8}-\d{6}-\d{3}(?:-[0-9a-fA-F]{32})?)\.dump$') {
  throw "Unsupported backup filename. Use a backup created by the current backup script."
}
$timestamp = $matches[1]
if ((Split-Path $mediaPath -Leaf) -cne "media-$timestamp") {
  throw "The media folder timestamp does not match the database dump."
}
$manifestPath = Join-Path (Split-Path $dumpPath -Parent) "manifest-$timestamp.json"
if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw "Matching backup manifest is missing: $manifestPath" }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($null -eq $manifest -or [string]$manifest.database -cne $db) { throw "Backup database '$($manifest.database)' does not match configured database '$db'." }
if ([string]$manifest.database_dump -cne $dumpLeaf) { throw "Manifest database dump name does not match the selected dump file." }
if ([string]$manifest.media_folder -cne (Split-Path $mediaPath -Leaf)) { throw "Manifest media folder does not match the selected media folder." }

$actualHash = (Get-FileHash -LiteralPath $dumpPath -Algorithm SHA256).Hash
if ($actualHash -cne [string]$manifest.database_dump_sha256) { throw "Database dump SHA-256 does not match its backup manifest. Restore refused." }

# Reject reparse points so the restore cannot follow links outside the selected backup.
$mediaRootItem = Get-Item -LiteralPath $mediaPath -Force
if ($mediaRootItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
  throw "Media backup folder cannot be a symbolic link or reparse point."
}
$mediaEntries = @(Get-ChildItem -LiteralPath $mediaPath -Force -Recurse)
if (@($mediaEntries | Where-Object { $_.Attributes -band [System.IO.FileAttributes]::ReparsePoint }).Count -gt 0) {
  throw "Media backup contains a symbolic link or reparse point. Restore refused."
}
$actualMediaFiles = @($mediaEntries | Where-Object { -not $_.PSIsContainer })
$actualMediaCount = $actualMediaFiles.Count
if ($null -eq $manifest.media_file_count -or [long]$manifest.media_file_count -ne $actualMediaCount) {
  throw "Media file count does not match its backup manifest. Restore refused."
}

if ($null -eq $manifest.media_integrity_version -or [string]$manifest.media_integrity_version -eq '') {
  $legacyMedia = $true
} elseif ([string]$manifest.media_integrity_version -eq '1') {
  $legacyMedia = $false
} else {
  throw 'Unsupported media integrity version. Restore refused.'
}
if (-not $legacyMedia) {
  if ($null -eq $manifest.media_files) { throw "Media integrity inventory is missing. Restore refused." }
  $expected = @{}
  foreach ($entry in @($manifest.media_files)) {
    if ($null -eq $entry) { throw "Media inventory contains an invalid entry. Restore refused." }
    $entryPath = [string]$entry.path
    $parts = $entryPath.Split('/')
    if ([string]::IsNullOrWhiteSpace($entryPath) -or $entryPath.StartsWith('/') -or
        $entryPath.Contains('\') -or $entryPath.Contains(':') -or
        @($parts | Where-Object { $_ -in @('', '.', '..') -or $_.StartsWith('.rms-media-') }).Count -gt 0) {
      throw "Media inventory contains an unsafe path. Restore refused."
    }
    if ($null -eq $entry.size -or [long]$entry.size -lt 0 -or
        [string]$entry.sha256 -notmatch '^[a-fA-F0-9]{64}$') {
      throw "Media inventory contains invalid integrity metadata. Restore refused."
    }
    if ($expected.ContainsKey($entryPath)) { throw "Media inventory contains a duplicate path. Restore refused." }
    $expected[$entryPath] = $entry
  }
  if ($expected.Count -ne $actualMediaCount) { throw "Media inventory count mismatch. Restore refused." }
  $mediaRoot = $mediaPath.TrimEnd('\', '/')
  foreach ($file in $actualMediaFiles) {
    $relative = $file.FullName.Substring($mediaRoot.Length).TrimStart('\', '/').Replace('\', '/')
    if (-not $expected.ContainsKey($relative)) { throw "Unexpected media file: $relative. Restore refused." }
    $entry = $expected[$relative]
    if ($file.Length -ne [long]$entry.size -or (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ne [string]$entry.sha256) {
      throw "Media SHA-256 or size mismatch: $relative. Restore refused."
    }
  }
} else {
  Write-Warning "Legacy backup: media integrity can only be checked by file count, not by content hash."
}

$running = @(docker compose ps --services --status running)
if ($LASTEXITCODE -ne 0 -or $running -notcontains "db") { throw "Start the AHT RMS database before restoring." }
docker compose exec -T db pg_isready -U $user -d $db
if ($LASTEXITCODE -ne 0) { throw "Database container is not ready." }

# Hold an exclusive lock for the entire destructive workflow, including health verification.
# Keep the lock file in place; closing the handle releases the lock without a delete/recreate race.
$lockPath = Join-Path ([System.IO.Path]::GetTempPath()) "aht-rms-windows-restore.lock"
try {
  $restoreLock = [System.IO.File]::Open($lockPath, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
} catch {
  throw "Another Windows restore is running or the restore lock is unavailable. No data was changed."
}
try {

# Recheck after acquiring the lock; pre-lock service state may be stale.
$running = @(docker compose ps --services --status running)
if ($LASTEXITCODE -ne 0 -or $running -notcontains "db" -or $running -notcontains "backend") {
  throw "Database and backend must be running to create the mandatory safety backup. Start AHT RMS and retry; no data was changed."
}

# Use a private staging archive for this invocation; concurrent preflights must never overwrite each other.
$stagingDump = "/tmp/aht-rms-restore-$([guid]::NewGuid().ToString('N')).dump"

# Copy and inspect the archive before any destructive operation.
docker compose cp $dumpPath "db:$stagingDump"
if ($LASTEXITCODE -ne 0) { throw "Could not copy the database dump into PostgreSQL container." }
docker compose exec -T db pg_restore --list $stagingDump | Out-Null
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL could not read the dump archive. Current data has not been changed." }

Write-Host "Backup preflight passed: database=$db; SHA-256=$actualHash; media files=$actualMediaCount"
Write-Warning "RESTORE IS DESTRUCTIVE: the current database will be replaced and the media volume will be cleared."
$requiredConfirmation = if ($legacyMedia) { "RESTORE LEGACY" } else { "RESTORE" }
$confirmation = Read-Host "Type $requiredConfirmation to continue"
if ($confirmation -cne $requiredConfirmation) {
  docker compose exec -T db sh -c "rm -f '$stagingDump'" | Out-Null
  throw "Restore cancelled. Current application data was not changed."
}

# Record the target services before quiescing them. A successful safety backup keeps
# them stopped, preventing writes between the rollback snapshot and replacement.
$restoreServicesToStop = @("frontend", "backend") | Where-Object { $running -contains $_ }
Write-Host "Creating an automatic safety backup of the current installation before restore..."
$safety = & (Join-Path $PSScriptRoot "backup-windows.ps1") -PassThru -LeaveStopped -RestoreLock $restoreLock
if ($null -eq $safety -or -not (Test-Path -LiteralPath $safety.DumpFile -PathType Leaf) -or
    -not (Test-Path -LiteralPath $safety.MediaFolder -PathType Container) -or
    -not (Test-Path -LiteralPath $safety.ManifestFile -PathType Leaf)) {
  # No destructive operation has started. Resume the original services if the
  # safety snapshot's completion signal is missing or its artifacts are invalid.
  if ($restoreServicesToStop.Count -gt 0) {
    docker compose start @restoreServicesToStop
    if ($LASTEXITCODE -ne 0) { Write-Warning "Could not restart all application services. Inspect docker compose ps immediately." }
  }
  throw "Safety backup did not produce all required artifacts. Restore was not started."
}

# Verify the application is still quiesced before replacing the database.
if ($restoreServicesToStop.Count -gt 0) {
  docker compose stop @restoreServicesToStop
  if ($LASTEXITCODE -ne 0) {
    docker compose start @restoreServicesToStop
    if ($LASTEXITCODE -ne 0) {
      Write-Error "Restore could not stop all application services, and restarting the target services also failed. Inspect docker compose ps immediately."
    }
    throw "Could not stop the application services safely. A restart was attempted; current data has not been restored."
  }
}

# Recreate the database so objects created after the selected backup cannot survive restore.
docker compose exec -T db psql -U $user -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS $quotedDb WITH (FORCE);"
if ($LASTEXITCODE -ne 0) { throw "Could not remove the current database. Application services remain stopped; current data is protected by the safety backup." }
docker compose exec -T db psql -U $user -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE $quotedDb OWNER $quotedUser;"
if ($LASTEXITCODE -ne 0) { throw "Could not recreate the application database. Application services remain stopped; restore from the automatic safety backup if needed." }
docker compose exec -T db pg_restore --single-transaction --exit-on-error --no-owner --no-privileges -U $user -d $db $stagingDump
if ($LASTEXITCODE -ne 0) { throw "Database restore failed. Application services remain stopped; restore from the automatic safety backup if needed." }

# Restore media through an isolated one-off container. The API stays stopped
# until the entire volume copy succeeds; no client can observe mixed generations.
$mediaHelper = $null
try {
  $mediaHelper = (docker compose run -d --no-deps --user root --entrypoint tail backend -f /dev/null | Select-Object -Last 1).Trim()
  if ($LASTEXITCODE -ne 0 -or $mediaHelper -notmatch '^[a-f0-9]{64}$') {
    throw "Could not start isolated media restore helper. Application services remain stopped."
  }
  docker exec $mediaHelper sh -c "mkdir -p /app/media && find /app/media -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +"
  if ($LASTEXITCODE -ne 0) { throw "Could not clear media volume. Application services remain stopped." }
  docker cp "$mediaPath/." "${mediaHelper}:/app/media/"
  if ($LASTEXITCODE -ne 0) { throw "Media copy failed. Application services remain stopped; use the safety backup to recover." }
  # docker cp creates root-owned files. Restore ownership so the unprivileged API
  # can read, update and delete restored attachments.
  docker exec $mediaHelper sh -c "chown -R appuser:appuser /app/media"
  if ($LASTEXITCODE -ne 0) { throw "Could not restore media ownership. Application services remain stopped; use the safety backup to recover." }
} finally {
  if ($mediaHelper -match '^[a-f0-9]{64}$') {
    docker rm -f $mediaHelper 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Warning "Could not remove isolated media helper: $mediaHelper" }
  }
}
docker compose start backend
if ($LASTEXITCODE -ne 0) {
  docker compose stop frontend backend | Out-Null
  if ($LASTEXITCODE -ne 0) { Write-Warning "Could not stop all application services after backend startup failed. Inspect docker compose ps immediately." }
  throw "Database and media restored, but backend did not start. Application stop was attempted; review logs before use."
}

docker compose start frontend
if ($LASTEXITCODE -ne 0) {
  docker compose stop frontend backend | Out-Null
  if ($LASTEXITCODE -ne 0) { Write-Warning "Could not stop all application services after frontend startup failed. Inspect docker compose ps immediately." }
  throw "Database and media restored, but frontend did not start. Application stop was attempted; review Docker Compose status before use."
}

$healthUrl = "http://localhost:$port/api/health/"
$deadline = (Get-Date).AddSeconds(90)
$healthy = $false
while ((Get-Date) -lt $deadline) {
  try {
    $response = Invoke-WebRequest -UseBasicParsing -Uri $healthUrl -TimeoutSec 4
    if ($response.StatusCode -eq 200) {
      $health = $response.Content | ConvertFrom-Json
      if ($health.status -eq "ok" -and $health.database -eq "connected") { $healthy = $true; break }
    }
  } catch { Start-Sleep -Seconds 3 }
}
if (-not $healthy) {
  docker compose stop frontend backend | Out-Null
  if ($LASTEXITCODE -ne 0) { Write-Warning "Could not stop all application services after failed health verification. Inspect docker compose ps immediately." }
  throw "Restore commands completed, but the health check failed. Application stop was attempted; verify database and media before use."
}

docker compose exec -T db sh -c "rm -f $stagingDump" | Out-Null
Write-Host "Database and media restore completed and the health check passed."
Write-Host "Verify login, return history, attachments, customer/supplier balances, and stock balances before returning the system to service."
} finally {
  try {
    if ($stagingDump) { docker compose exec -T db sh -c "rm -f $stagingDump" 2>$null }
  } catch { Write-Warning "Could not remove temporary restore archive: $($_.Exception.Message)" }
  if ($restoreLock) { $restoreLock.Dispose() }
}
