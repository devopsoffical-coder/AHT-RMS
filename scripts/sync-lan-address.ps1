# Run on the Windows Docker host, not inside a container.
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$adapters = @()
$routes = @(Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
    Where-Object { $_.NextHop -ne '0.0.0.0' } | Sort-Object RouteMetric, InterfaceMetric)
$ordered = @(Get-NetAdapter -ErrorAction Stop | Sort-Object {
    $idx = $_.ifIndex
    $route = @($routes | Where-Object { $_.InterfaceIndex -eq $idx } | Select-Object -First 1)
    if ($route.Count) { $route[0].RouteMetric + $route[0].InterfaceMetric } else { 999999 }
})
foreach ($adapter in $ordered) {
    if ($adapter.Status -ne 'Up' -or $adapter.InterfaceDescription -match 'Hyper-V|Virtual|VMware|Loopback|Docker|TAP|TUN|WireGuard|VPN') { continue }
    $ip = Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.AddressState -eq 'Preferred' -and $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' } |
        Select-Object -First 1
    if ($ip) {
        $adapters += @{ id = $adapter.InterfaceGuid.ToString(); name = $adapter.Name; address = $ip.IPAddress }
    }
}
$json = ConvertTo-Json -InputObject @($adapters) -Depth 4 -Compress
Push-Location $project
try {
    $json | & docker compose exec -T backend python manage.py sync_lan_address
    if ($LASTEXITCODE -ne 0) { throw "LAN sync failed: $LASTEXITCODE" }
} finally { Pop-Location }
