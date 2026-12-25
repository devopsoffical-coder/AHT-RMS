# Register a per-user Windows scheduled task. Docker Desktop must be running.
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'sync-lan-address.ps1'
if (-not (Test-Path $script)) { throw "Missing script: $script" }
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script
if ($LASTEXITCODE -ne 0) { throw 'Initial LAN synchronization failed. Start Docker Desktop and retry.' }
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'AHT-RMS-LAN-Autodiscovery' -Action $action -Trigger $trigger -Settings $settings -Description 'Syncs the physical LAN address to the local AHT RMS backend every five minutes.' -Force | Out-Null
Write-Host 'LAN autodiscovery enabled. Verify in AHT RMS network settings.'
