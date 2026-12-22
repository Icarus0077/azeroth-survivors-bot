$ErrorActionPreference = 'Stop'

$gameUrl = 'https://wow.aethus.pl/'
$profilePath = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'artifacts\background-brave'))
$portFile = Join-Path $profilePath 'DevToolsActivePort'

function Get-GameTabCount {
    if (-not (Test-Path -LiteralPath $portFile)) { return $null }
    try {
        $portLines = [System.IO.File]::ReadAllLines($portFile)
        if ($portLines.Count -lt 2) { return $null }
        $port = [int]$portLines[0]
        $version = Invoke-RestMethod -Uri "http://127.0.0.1:$port/json/version" -TimeoutSec 2
        if (-not $version.webSocketDebuggerUrl.EndsWith($portLines[1])) { return $null }
        $tabs = @(Invoke-RestMethod -Uri "http://127.0.0.1:$port/json/list" -TimeoutSec 2)
        return @($tabs | Where-Object { $_.type -eq 'page' -and $_.url.StartsWith($gameUrl) }).Count
    } catch {
        return $null
    }
}

$tabCount = Get-GameTabCount
if ($tabCount -eq 1) {
    Write-Host 'Het Brave-speltabblad staat al open.'
    exit 0
}
if ($null -ne $tabCount -and $tabCount -gt 1) {
    Write-Error 'Er staan meerdere speltabbladen in het botprofiel open. Sluit de extra tabbladen.'
    exit 1
}

$brave = $null
foreach ($root in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
    if (-not $root) { continue }
    $candidate = Join-Path $root 'BraveSoftware\Brave-Browser\Application\brave.exe'
    if (Test-Path -LiteralPath $candidate) {
        $brave = $candidate
        break
    }
}
if (-not $brave) {
    Write-Error 'Brave is niet gevonden in Program Files.'
    exit 1
}

$arguments = @("--user-data-dir=`"$profilePath`"", '--new-window')
if ($null -eq $tabCount) {
    $arguments += @('--remote-debugging-port=0', '--no-first-run',
                    '--no-default-browser-check', '--disable-background-timer-throttling',
                    '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows',
                    '--window-size=1727,1371')
}
$arguments += $gameUrl
Write-Host 'Brave wordt met Azeroth Survivors geopend...'
Start-Process -FilePath $brave -ArgumentList $arguments

$deadline = (Get-Date).AddSeconds(45)
do {
    Start-Sleep -Milliseconds 500
    $tabCount = Get-GameTabCount
    if ($tabCount -eq 1) {
        Write-Host 'Brave en de spelpagina zijn klaar.'
        exit 0
    }
    if ($null -ne $tabCount -and $tabCount -gt 1) {
        Write-Error 'Er staan meerdere speltabbladen in het botprofiel open. Sluit de extra tabbladen.'
        exit 1
    }
} while ((Get-Date) -lt $deadline)

Write-Error 'Brave opende het speltabblad niet binnen 45 seconden. Python is niet gestart.'
exit 1
