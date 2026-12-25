# Run on the Windows Docker host, not inside a container.
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$routes = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' |
    Where-Object { $_.NextHop -ne '0.0.0.0' } |
    Sort-Object RouteMetric, InterfaceMetric
$selected = $null
foreach ($route in $routes) {
    $adapter = Get-NetAdapter -InterfaceIndex $route.InterfaceIndex -ErrorAction SilentlyContinue
    if (-not $adapter -or $adapter.Status -ne 'Up' -or
        $adapter.InterfaceDescription -match 'Hyper-V|Virtual|VMware|Loopback|Docker|TAP|TUN|WireGuard|VPN') { continue }
    $ip = Get-NetIPAddress -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 |
        Where-Object { $_.AddressState -eq 'Preferred' -and
            $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' } |
        Select-Object -First 1
    if ($ip) { $selected = $ip.IPAddress; break }
}
if (-not $selected) { throw 'No active physical LAN adapter with a default route was found.' }
Push-Location $project
try {
    & docker compose exec -T backend python manage.py sync_lan_address $selected
    if ($LASTEXITCODE -ne 0) { throw "LAN sync failed: $LASTEXITCODE" }
} finally { Pop-Location }
