param(
  [string]$BackupRoot = "E:/المرتجعات/AHT-RMS-BACKUP",
  [switch]$PassThru,
  [switch]$LeaveStopped,
  [System.IO.FileStream]$RestoreLock
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if ($LeaveStopped -and $null -eq $RestoreLock) { throw "LeaveStopped is reserved for a restore holding the exclusive lock." }
if ([string]::IsNullOrWhiteSpace($BackupRoot)) { throw "BackupRoot cannot be empty." }
$backupRoot = [System.IO.Path]::GetFullPath($BackupRoot)
$separators = [char[]]@([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar)
$projectRoot = [System.IO.Path]::GetFullPath((Get-Location).Path).TrimEnd($separators)
$normalizedBackupRoot = $backupRoot.TrimEnd($separators)
$projectPrefix = $projectRoot + [System.IO.Path]::DirectorySeparatorChar
if ($normalizedBackupRoot.Equals($projectRoot, [System.StringComparison]::OrdinalIgnoreCase) -or
    $normalizedBackupRoot.StartsWith($projectPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
  throw "BackupRoot must be outside the AHT RMS project folder."
}
$backupDrive = [System.IO.Path]::GetPathRoot($backupRoot)
if (-not (Test-Path -LiteralPath $backupDrive -PathType Container)) {
  throw "Backup drive is unavailable: $backupDrive. Connect drive E: or pass another external BackupRoot."
}
New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null

$timestamp = (Get-Date -Format "yyyyMMdd-HHmmss-fff") + "-" + [guid]::NewGuid().ToString("N")

if (-not (Test-Path ".env" -PathType Leaf)) { throw "Missing .env file. Configure the application before taking a backup." }
$values = @{}
Get-Content ".env" | ForEach-Object {
  if ($_ -match '^\s*([^#=]+)\s*=\s*(.*)\s*$') { $values[$matches[1].Trim()] = $matches[2].Trim() }
}
$db = if ($values.POSTGRES_DB) { $values.POSTGRES_DB } else { "aht_rms" }
$user = if ($values.POSTGRES_USER) { $values.POSTGRES_USER } else { "aht_rms" }

# Serialize standalone backups with destructive restores. The restore caller
# passes its already-held handle so its mandatory safety snapshot cannot deadlock.
$backupLock = $null
if ($null -eq $RestoreLock) {
  $lockPath = Join-Path ([System.IO.Path]::GetTempPath()) "aht-rms-windows-restore.lock"
  try {
    $backupLock = [System.IO.File]::Open($lockPath, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
  } catch {
    throw "Another backup or restore is running. No backup was started."
  }
} elseif (-not $RestoreLock.CanRead) {
  throw "The restore lock is not held."
}
try {

$running = @(docker compose ps --services --status running)
if ($LASTEXITCODE -ne 0) { throw "Could not inspect Docker Compose service status." }
if ($running -notcontains "db" -or $running -notcontains "backend") {
  throw "Start AHT RMS first. The database and backend containers must be running before backup."
}

$stoppedForBackup = @()
$dumpName = "aht-rms-$timestamp.dump"
$dumpPath = Join-Path $backupRoot $dumpName
$mediaPath = Join-Path $backupRoot "media-$timestamp"
$manifestPath = Join-Path $backupRoot "manifest-$timestamp.json"
$completed = $false
$restartFailed = $false

try {
  # Quiesce all application traffic so database and uploaded-file snapshots align.
  $toStop = @("frontend", "backend") | Where-Object { $running -contains $_ }
  if ($toStop.Count -gt 0) {
    # Record intended services before stopping: Compose may partially stop services
    # and still return an error, so the finally block must attempt to restart all.
    $stoppedForBackup = @($toStop)
    docker compose stop @toStop
    if ($LASTEXITCODE -ne 0) { throw "Could not stop application services for a consistent backup." }
  }

  docker compose exec -T db pg_dump -U $user -d $db -Fc -f "/tmp/$dumpName"
  if ($LASTEXITCODE -ne 0) { throw "PostgreSQL custom-format backup failed." }
  # A successful dump command alone is not proof that the archive can be read.
  # Check its table of contents before marking the safety backup complete.
  docker compose exec -T db pg_restore --list "/tmp/$dumpName" | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "PostgreSQL could not read the newly created backup archive." }

  docker compose cp "db:/tmp/$dumpName" $dumpPath
  if ($LASTEXITCODE -ne 0) { throw "Could not copy the database dump from PostgreSQL container." }
  if (-not (Test-Path $dumpPath -PathType Leaf) -or (Get-Item $dumpPath).Length -le 0) {
    throw "The database dump is missing or empty."
  }

  # docker cp can read from a stopped container; the backend's named media volume remains mounted.
  docker compose cp "backend:/app/media" $mediaPath
  if ($LASTEXITCODE -ne 0) { throw "Could not copy uploaded files from the backend media volume." }
  if (-not (Test-Path $mediaPath -PathType Container)) { throw "The media backup folder was not created." }

  $mediaFiles = @()
  $mediaRootItem = Get-Item -LiteralPath $mediaPath -Force
  if ($mediaRootItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { throw "Media backup root is a reparse point." }
  $mediaEntries = @(Get-ChildItem -LiteralPath $mediaPath -Force -Recurse)
  if (@($mediaEntries | Where-Object { $_.Attributes -band [System.IO.FileAttributes]::ReparsePoint }).Count -gt 0) { throw "Media backup contains a symbolic link or reparse point. Backup refused." }
  $mediaRoot = (Resolve-Path -LiteralPath $mediaPath).Path.TrimEnd('\', '/')
  foreach ($file in @(Get-ChildItem -LiteralPath $mediaRoot -File -Recurse -Force | Sort-Object FullName)) {
    $relative = $file.FullName.Substring($mediaRoot.Length).TrimStart('\', '/').Replace('\', '/')
    $mediaFiles += [pscustomobject]@{ path = $relative; sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash; size = $file.Length }
  }
  $manifest = [ordered]@{
    media_integrity_version = 1
    media_files = $mediaFiles
    created_at = (Get-Date).ToString("o")
    database = $db
    database_dump = $dumpName
    database_dump_sha256 = (Get-FileHash -LiteralPath $dumpPath -Algorithm SHA256).Hash
    media_folder = (Split-Path $mediaPath -Leaf)
    media_file_count = @(Get-ChildItem -LiteralPath $mediaPath -File -Recurse -Force -ErrorAction SilentlyContinue).Count
    consistency = "frontend and backend stopped while database and media snapshots were taken"
  }
  $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $manifestPath -Encoding UTF8
  $completed = $true
}
finally {
  # Remove only this run's incomplete artifacts. A completed backup is preserved
  # even if restarting an application service subsequently fails.
  if (-not $completed) {
    foreach ($partialPath in @($dumpPath, $mediaPath, $manifestPath)) {
      try {
        if (Test-Path -LiteralPath $partialPath) {
          Remove-Item -LiteralPath $partialPath -Recurse -Force -ErrorAction Stop
        }
      } catch {
        Write-Warning "Could not remove incomplete backup artifact '$partialPath': $($_.Exception.Message)"
      }
    }
  }
  # Clean the temporary archive before restart errors can interrupt finally.
  try {
    docker compose exec -T db sh -c "rm -f '/tmp/$dumpName'" 2>$null
    if ($LASTEXITCODE -ne 0) { Write-Warning "Could not remove the temporary database archive from the container." }
  } catch { Write-Warning "Could not remove the temporary database archive: $($_.Exception.Message)" }
  if ($stoppedForBackup.Count -gt 0 -and (-not $completed -or -not $LeaveStopped)) {
    try {
      docker compose start @stoppedForBackup
      if ($LASTEXITCODE -ne 0) { $restartFailed = $true }
    } catch { $restartFailed = $true }
    if ($restartFailed) { Write-Warning "One or more application services could not be restarted. Run docker compose ps and inspect logs." }
  }
}

if (-not $completed) { throw "Backup did not complete. Check the error above and do not use partial backup files." }
if ($restartFailed) { throw "Backup files were created, but application restart failed. Inspect Docker Compose status before using the system." }
Write-Host "Backup completed: $dumpPath"
Write-Host "Media copy: $mediaPath"
Write-Host "Manifest includes the database SHA-256. Keep all three together and store a second copy on a separate disk."

# Machine-readable completion signal for restore; never emitted on failure.
if ($PassThru) { [pscustomobject]@{ DumpFile = $dumpPath; MediaFolder = $mediaPath; ManifestFile = $manifestPath } }

} finally {
  if ($null -ne $backupLock) { $backupLock.Dispose() }
}
