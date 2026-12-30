$ErrorActionPreference = 'Stop'

$gameUrl = 'https://wow.aethus.pl/'
$profilePath = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'artifacts\background-brave'))
$portFile = Join-Path $profilePath 'DevToolsActivePort'

function Get-BraveSession {
    if (-not (Test-Path -LiteralPath $portFile)) { return $null }
    try {
        $portLines = [System.IO.File]::ReadAllLines($portFile)
        if ($portLines.Count -lt 2) { return $null }
        $port = [int]$portLines[0]
        $version = Invoke-RestMethod -Uri "http://127.0.0.1:$port/json/version" -TimeoutSec 2
        if (-not $version.webSocketDebuggerUrl.EndsWith($portLines[1])) { return $null }
        $tabs = Invoke-RestMethod -Uri "http://127.0.0.1:$port/json/list" -TimeoutSec 2
        $pages = @($tabs | Where-Object { $_.type -eq 'page' })
        return [pscustomobject]@{
            Port = $port
            GameTabs = @($pages | Where-Object { $_.url -and $_.url.StartsWith($gameUrl) }).Count
            Pages = $pages
        }
    } catch {
        return $null
    }
}

function Wait-BraveSession([switch]$WithGame) {
    $deadline = (Get-Date).AddSeconds(45)
    do {
        Start-Sleep -Milliseconds 500
        $current = Get-BraveSession
        if ($null -ne $current -and (-not $WithGame -or $current.GameTabs -gt 0)) {
            return $current
        }
    } while ((Get-Date) -lt $deadline)
    Write-Error 'Brave of het speltabblad werd niet binnen 45 seconden bereikbaar. Python is niet gestart.'
}

$session = Get-BraveSession
if ($null -eq $session -or $session.GameTabs -eq 0) {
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

$arguments = @("--user-data-dir=`"$profilePath`"")
$restore = $false
if ($null -eq $session) {
    $arguments += @('--remote-debugging-port=0', '--no-first-run',
                    '--no-default-browser-check', '--disable-background-timer-throttling',
                    '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows',
                    '--window-size=1727,1371')
    # Restore a saved session without requesting an extra tab or window.
    $restore = Test-Path -Path (Join-Path $profilePath 'Default\Sessions\Session_*') -PathType Leaf
    if ($restore) {
        Write-Host 'Het Brave-profiel voor Azeroth Survivors wordt hersteld...'
        Start-Process -FilePath $brave -ArgumentList $arguments
        $session = Wait-BraveSession
    }
}

if ($restore -or ($null -ne $session -and $session.GameTabs -eq 0)) {
    # The first page may appear before Brave finishes session restoration.
    Start-Sleep -Seconds 3
    $session = Get-BraveSession
    if ($null -eq $session) {
        Write-Error 'Het Brave-profiel is niet meer bereikbaar. Python is niet gestart.'
    }
}

if ($null -eq $session -or $session.GameTabs -eq 0) {
    Write-Host 'Het speltabblad wordt in Brave geopend...'
    Start-Process -FilePath $brave -ArgumentList ($arguments + @('--new-window', $gameUrl))
    $session = Wait-BraveSession -WithGame
}

if ($restore) {
    # Only retire old launcher placeholders restored in this dedicated profile.
    # Never close tabs in a browser that was already running.
    foreach ($page in $session.Pages) {
        if ($page.url -ceq 'about:blank' -and $page.title -in @('', 'about:blank') -and
            -not $page.openerId -and $page.id -match '^[a-f0-9]+$') {
            try {
                $null = Invoke-RestMethod -Uri "http://127.0.0.1:$($session.Port)/json/close/$($page.id)" -TimeoutSec 2
            } catch {
                Write-Warning 'Het herstelde lege tabblad kon niet worden gesloten.'
            }
        }
    }
}

Write-Host "$($session.GameTabs) Brave-speltabblad(en) gevonden. Nu start de Python-bewaker."
