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

Write-Warning "RESTORE IS DESTRUCTIVE: the current database will be replaced and /app/media will be cleared."
$confirmation = Read-Host "Type RESTORE to continue"
if ($confirmation -cne "RESTORE") { throw "Restore cancelled." }

docker compose exec -T db pg_isready -U $user -d $db
if ($LASTEXITCODE -ne 0) { throw "Database container is not ready. Start the application first." }

$dumpPath = (Resolve-Path -LiteralPath $DumpFile).Path
$mediaPath = (Resolve-Path -LiteralPath $MediaFolder).Path
docker compose cp $dumpPath "db:/tmp/aht-rms-restore.dump"
if ($LASTEXITCODE -ne 0) { throw "Could not copy the database dump into PostgreSQL container." }

docker compose exec -T db pg_restore --clean --if-exists --no-owner --no-privileges -U $user -d $db /tmp/aht-rms-restore.dump
if ($LASTEXITCODE -ne 0) { throw "Database restore failed. Review PostgreSQL output before restarting the application." }

docker compose exec -T backend sh -c "mkdir -p /app/media && find /app/media -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +"
if ($LASTEXITCODE -ne 0) { throw "Could not prepare the media directory." }
docker compose cp "$mediaPath/." "backend:/app/media/"
if ($LASTEXITCODE -ne 0) { throw "Database restored, but media restore failed. Keep the backup and resolve the media copy before use." }

Write-Host "Database and media restore commands completed. Verify login, return history, attachments, and balances before returning the system to service."
