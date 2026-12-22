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
if ($null -eq $tabCount -or $tabCount -eq 0) {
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
}

if ($null -eq $tabCount) {
    # Let Brave restore its previous tabs before adding a new game tab.
    $arguments = @("--user-data-dir=`"$profilePath`"", '--new-window',
                   '--remote-debugging-port=0', '--no-first-run',
                   '--no-default-browser-check', '--disable-background-timer-throttling',
                   '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows',
                   '--window-size=1727,1371', 'about:blank')
    Write-Host 'Brave wordt gestart; bestaande tabbladen worden eerst hersteld...'
    Start-Process -FilePath $brave -ArgumentList $arguments
    $deadline = (Get-Date).AddSeconds(45)
    do {
        Start-Sleep -Milliseconds 500
        $tabCount = Get-GameTabCount
    } while ($null -eq $tabCount -and (Get-Date) -lt $deadline)
}

if ($null -eq $tabCount) {
    Write-Error 'Het Brave-profiel werd niet bereikbaar. Python is niet gestart.'
    exit 1
}

# The first page may appear before Brave finishes session restoration.
Start-Sleep -Seconds 3
$tabCount = Get-GameTabCount
if ($null -eq $tabCount) {
    Write-Error 'Het Brave-profiel is niet meer bereikbaar. Python is niet gestart.'
    exit 1
}

if ($tabCount -eq 0) {
    Write-Host 'Het speltabblad wordt in Brave geopend...'
    Start-Process -FilePath $brave -ArgumentList @("--user-data-dir=`"$profilePath`"",
                                                    '--new-window', $gameUrl)
    $deadline = (Get-Date).AddSeconds(45)
    do {
        Start-Sleep -Milliseconds 500
        $tabCount = Get-GameTabCount
    } while (($null -eq $tabCount -or $tabCount -eq 0) -and (Get-Date) -lt $deadline)
}

if ($null -eq $tabCount -or $tabCount -eq 0) {
    Write-Error 'Brave opende het speltabblad niet binnen 45 seconden. Python is niet gestart.'
    exit 1
}

Write-Host "$tabCount Brave-speltabblad(en) gevonden. Nu start de Python-bewaker."
