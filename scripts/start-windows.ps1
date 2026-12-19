$ErrorActionPreference = "Stop"
if (-not (Test-Path ".env")) {
  Copy-Item ".env.example" ".env"
  Write-Host "Created .env. Edit the database password and Django secret before production use."
}
docker compose up -d
if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed to start. On a new offline server, import the image bundle first." }
Write-Host "AHT RMS started. Open http://localhost:8080 or http://SERVER-IP:8080 from a PC on the office LAN."
