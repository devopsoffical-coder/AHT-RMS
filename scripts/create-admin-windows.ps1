$ErrorActionPreference = "Stop"
docker compose exec backend python manage.py createsuperuser
if ($LASTEXITCODE -ne 0) { throw "Could not create the local operator account. Confirm that AHT RMS is running." }
Write-Host "Operator account created. Sign in at http://localhost:8080/admin/ then open the AHT RMS dashboard."
