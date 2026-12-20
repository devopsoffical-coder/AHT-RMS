$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
docker compose exec backend python manage.py createsuperuser
if ($LASTEXITCODE -ne 0) { throw "Could not create the local operator account. Confirm that AHT RMS is running." }

$port = 8080
if (Test-Path ".env") {
  $line = Get-Content ".env" | Where-Object { $_ -match '^\s*APP_PORT\s*=' } | Select-Object -First 1
  if ($line -match '^\s*APP_PORT\s*=\s*([0-9]+)\s*$') { $port = [int]$matches[1] }
}
Write-Host "Operator account created. Sign in at http://localhost:$port/admin/ then open the AHT RMS dashboard."
