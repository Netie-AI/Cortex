# Start the one Netie app on this Windows computer, without Docker: the app, and the slide maker hidden beside it.
# NOT TRIED on Windows yet: written and read by a parser on another system. Steps: docs/INSTALL_ONE_APP.md
#
# Both listen on 127.0.0.1 only, so nothing can be opened from another computer. Enter in this window stops both.
# Needs git and uv, and Microsoft Edge or Chrome for the slides. No key is asked for or kept here.
# The program is this checkout, as it is: it is never updated by itself. Packages come from uv.lock, with hashes.
# The slide maker comes at the commit in requirements\app-parts.txt.
param(
    [string]$Folder = $(if ($env:NETIE_APP_FOLDER) { $env:NETIE_APP_FOLDER } else { Join-Path $env:USERPROFILE "NetieApp" }),
    [int]$Port = 8020,
    [int]$DeckPort = 8790,
    [switch]$NoSlides
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$program = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$started = New-Object System.Collections.ArrayList

# The next five are the ones of start-netie-crew.ps1, which has to stay one file.
function Say($text) {
    Write-Host $text
    try { Add-Content -Path (Join-Path $Folder "start.log") -Value "$(Get-Date -Format 'HH:mm:ss') $text" } catch { }
}
function Need($name, $how) {
    $found = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $found) { throw "$name is missing. $how" }
    return $found.Source
}
function Run($what, $file, $arguments) {
    & $file @arguments
    if ($LASTEXITCODE -ne 0) { throw "$what did not work (code $LASTEXITCODE)." }
}
function Start-Part($name, $file, $arguments, $dir) {
    $log = Join-Path $Folder "$name.log"
    $p = Start-Process -FilePath $file -ArgumentList $arguments -WorkingDirectory $dir -PassThru `
        -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError "$log.err"
    [void]$started.Add($p)
    return $p
}
function Wait-For($name, $url, $process, $seconds) {
    for ($i = 0; $i -lt $seconds; $i++) {
        try { Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3 | Out-Null; Say "  $name is ready"; return } catch { }
        if ($process.HasExited) { break }
        Start-Sleep -Seconds 1
    }
    throw "$name did not start. Look at $(Join-Path $Folder "$name.log.err")"
}

try {
    New-Item -ItemType Directory -Force -Path $Folder | Out-Null
    $git = Need "git" "Install it from https://git-scm.com"
    $uv = Need "uv" "Install it from https://docs.astral.sh/uv"
    $ports = @($Port)
    if (-not $NoSlides) { $ports += $DeckPort }
    foreach ($one in $ports) {
        if (Get-NetTCPConnection -LocalPort $one -State Listen -ErrorAction SilentlyContinue) {
            throw "Port $one is already in use. Nothing was stopped. Close that program, or start this with -Port or -DeckPort and another number."
        }
    }

    Say "1 of 3: installing the app"
    $appEnv = Join-Path $Folder "app-env"
    $env:UV_PROJECT_ENVIRONMENT = $appEnv
    Run "Installing the app" $uv @("sync", "-q", "--frozen", "--extra", "scans", "--python", "3.11", "--project", $program)
    Remove-Item Env:UV_PROJECT_ENVIRONMENT
    $py = Join-Path $appEnv "Scripts\python.exe"

    if (-not $NoSlides) {
        Say "2 of 3: installing the slide maker"
        $part = Get-Content (Join-Path $program "requirements\app-parts.txt") | Where-Object { $_ -like "deck-engine *" } | Select-Object -First 1
        if (-not $part) { throw "requirements\app-parts.txt does not name deck-engine." }
        $words = $part -split "\s+"
        $deck = Join-Path $Folder "deck-engine"
        if (-not (Test-Path (Join-Path $deck ".git"))) {
            Run "Download of the slide maker" $git @("clone", "-q", $words[1], $deck)
        }
        $have = & $git -C $deck rev-parse HEAD
        if ($have -ne $words[2]) {
            Run "Download of the slide maker" $git @("-C", $deck, "fetch", "-q", "origin", $words[2])
            Run "Choosing the version of the slide maker" $git @("-C", $deck, "checkout", "-q", "--detach", $words[2])
        }
        $deckEnv = Join-Path $Folder "deck-env"
        $deckPy = Join-Path $deckEnv "Scripts\python.exe"
        if (-not (Test-Path $deckPy)) { Run "Python for the slide maker" $uv @("venv", "-q", "--python", "3.13", $deckEnv) }
        Run "Installing the slide maker" $uv @("pip", "install", "-q", "-p", $deckPy, "-r", (Join-Path $deck "requirements.txt"))
    }

    Say "3 of 3: starting"
    if (-not $NoSlides) {
        $p = Start-Part "Slides" $deckPy @("-m", "deck_engine", "serve", "--host", "127.0.0.1", "--port", "$DeckPort") $deck
        Wait-For "Slides" "http://127.0.0.1:$DeckPort/health" $p 60
        $env:CREW_DECK_URL = "http://127.0.0.1:$DeckPort"
    }
    $data = Join-Path $Folder "data"
    $env:CREW_DATA_DIR = $data
    $env:CREW_AUDIENCE = "customer"
    $env:CREW_SIGNIN = "1"
    $env:CREW_ROUTINES = "1"
    $env:CREW_LIVE_PROBES = "0"
    $env:LITELLM_LOCAL_MODEL_COST_MAP = "True"
    $env:PYTHONUTF8 = "1"
    $p = Start-Part "App" $py @("-m", "CortexOS.crew", "--host", "127.0.0.1", "--port", "$Port") $program
    Wait-For "App" "http://127.0.0.1:$Port/healthz" $p 120

    $codeFile = Join-Path $data "signin-setup-code.txt"
    if (Test-Path $codeFile) {
        # Not through Say: the code belongs on the screen and not in start.log.
        Write-Host ""
        Write-Host "  There is no owner yet. Setup code: $((Get-Content $codeFile -Raw).Trim())"
        Write-Host ""
    }
    Say "Ready: http://127.0.0.1:$Port/app"
    Start-Process "http://127.0.0.1:$Port/app"
    Read-Host "Press Enter here to stop the app"
} catch {
    Say "STOPPED: $($_.Exception.Message)"
    Read-Host "Press Enter to close"
} finally {
    foreach ($p in $started) {
        if (-not $p.HasExited) { cmd.exe /c "taskkill /PID $($p.Id) /T /F >nul 2>&1" }
    }
}
