param([switch]$LockAlreadyHeld)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
. (Join-Path $PSScriptRoot "backup-restore-lock.ps1")
$operationLock = $null
if (-not $LockAlreadyHeld) {
  $operationLock = Enter-AhtRmsBackupRestoreLock
}

try {
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss-fff"
$backupRoot = if ($env:AHT_RMS_BACKUP_ROOT -and $env:AHT_RMS_BACKUP_ROOT.Trim()) {
  [Environment]::ExpandEnvironmentVariables($env:AHT_RMS_BACKUP_ROOT.Trim())
} else {
  "E:\المرتجعات\AHT-RMS-BACKUP"
}
New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null

if (-not (Test-Path ".env" -PathType Leaf)) { throw "Missing .env file. Configure the application before taking a backup." }
$values = @{}
Get-Content ".env" | ForEach-Object {
  if ($_ -match '^\s*([^#=]+)\s*=\s*(.*)\s*$') { $values[$matches[1].Trim()] = $matches[2].Trim() }
}
$db = if ($values.POSTGRES_DB) { $values.POSTGRES_DB } else { "aht_rms" }
$user = if ($values.POSTGRES_USER) { $values.POSTGRES_USER } else { "aht_rms" }

# Read the actual container state instead of relying on the --services text output,
# which can be empty on some Compose/PowerShell combinations even when containers are healthy.
$composePsOutput = @(docker compose ps --format json)
$composePsExitCode = $LASTEXITCODE
if ($composePsExitCode -ne 0) { throw "Could not inspect Docker Compose service status." }
$composeContainers = @(
  foreach ($line in $composePsOutput) {
    if (-not [string]::IsNullOrWhiteSpace([string]$line)) {
      try { $line | ConvertFrom-Json -ErrorAction Stop }
      catch { throw "Docker Compose returned an unreadable container status record: $line" }
    }
  }
)
$running = @(
  $composeContainers |
    Where-Object { $_.State -eq "running" } |
    ForEach-Object { [string]$_.Service } |
    Sort-Object -Unique
)
if ($running -notcontains "db" -or $running -notcontains "backend") {
  $observed = if ($composeContainers.Count -gt 0) {
    ($composeContainers | ForEach-Object { "$($_.Service)=$($_.State)" }) -join ", "
  } else { "no containers returned" }
  throw "The database and backend containers must be running before backup. Detected: $observed"
}

$stoppedForBackup = @()
$dumpName = "aht-rms-$timestamp.dump"
$dumpPath = Join-Path $backupRoot $dumpName
$mediaPath = Join-Path $backupRoot "media-$timestamp"
$completed = $false

try {
  # Quiesce all application traffic so database and uploaded-file snapshots align.
  $toStop = @("frontend", "backend") | Where-Object { $running -contains $_ }
  if ($toStop.Count -gt 0) {
    docker compose stop @toStop
    if ($LASTEXITCODE -ne 0) { throw "Could not stop application services for a consistent backup." }
    $stoppedForBackup = @($toStop)
  }

  docker compose exec -T db sh -c "pg_dump -U '$user' -d '$db' -Fc -f '/tmp/$dumpName'"
  if ($LASTEXITCODE -ne 0) { throw "PostgreSQL custom-format backup failed." }

  # Validate that PostgreSQL can read the archive before copying or accepting it.
  docker compose exec -T db pg_restore --list "/tmp/$dumpName" | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "PostgreSQL could not read the generated backup archive." }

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
  $mediaRoot = (Resolve-Path -LiteralPath $mediaPath).Path.TrimEnd([char]92, '/')
  foreach ($file in @(Get-ChildItem -LiteralPath $mediaRoot -File -Recurse -Force | Sort-Object FullName)) {
    $relative = $file.FullName.Substring($mediaRoot.Length).TrimStart([char]92, '/').Replace('\', '/')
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
  $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $backupRoot "manifest-$timestamp.json") -Encoding UTF8
  $completed = $true
}
finally {
  if ($stoppedForBackup.Count -gt 0) {
    docker compose start @stoppedForBackup
    if ($LASTEXITCODE -ne 0) {
      Write-Error "Backup operation ended, but one or more application services could not be restarted. Run docker compose ps and inspect logs."
    }
  }
  docker compose exec -T db sh -c "rm -f '/tmp/$dumpName'" 2>$null
}

if (-not $completed) { throw "Backup did not complete. Check the error above and do not use partial backup files." }
Write-Host "Backup completed: $dumpPath"
Write-Host "Media copy: $mediaPath"
Write-Host "Manifest includes the database SHA-256. Keep all three together and store a second copy on a separate disk."
}
finally {
  if ($null -ne $operationLock) {
    Exit-AhtRmsBackupRestoreLock -Mutex $operationLock
  }
}
