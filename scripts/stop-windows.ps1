$ErrorActionPreference = "Stop"
docker compose down
if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed to stop cleanly." }
Write-Host "AHT RMS stopped. Persistent database and uploaded files were retained."
