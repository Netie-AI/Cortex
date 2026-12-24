# Start the one Netie app on this Windows computer, without Docker: the app, and hidden beside it the slide maker and the
# business data, which works out the figures for Numbers and slides.
# NOT TRIED on Windows yet: written and read by a parser on another system. Steps: docs/INSTALL_ONE_APP.md
#
# All listen on 127.0.0.1 only, so nothing can be opened from another computer. Enter in this window stops them.
# Needs git and uv, Microsoft Edge or Chrome for the slides, and PostgreSQL 16 for the business data. Of PostgreSQL only the
# programs are used: the database is one of its own in this folder. No key is asked for or kept here.
# The program is this checkout, as it is: it is never updated by itself. Packages come from uv.lock, with hashes.
# The slide maker and the business data come at the commits in requirements\app-parts.txt.
param(
    [string]$Folder = $(if ($env:NETIE_APP_FOLDER) { $env:NETIE_APP_FOLDER } else { Join-Path $env:USERPROFILE "NetieApp" }),
    [int]$Port = 8020,
    [int]$DeckPort = 8790,
    [int]$GatePort = 8011,
    [int]$FiguresPort = 8012,
    [int]$AskPort = 8013,
    [int]$DbPort = 8014,
    [ValidatePattern('^[a-z0-9][a-z0-9_-]{0,40}$')][string]$Data = "data",
    [string]$PgBin = (Join-Path $env:ProgramFiles "PostgreSQL\16\bin"),
    [switch]$NoSlides,
    [switch]$NoFigures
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
function Get-Part($name) {
    $part = Get-Content (Join-Path $program "requirements\app-parts.txt") | Where-Object { $_ -like "$name *" } | Select-Object -First 1
    if (-not $part) { throw "requirements\app-parts.txt does not name $name." }
    $words = $part -split "\s+"
    $dir = Join-Path $Folder $name
    if (-not (Test-Path (Join-Path $dir ".git"))) { Run "Download of $name" $git @("clone", "-q", $words[1], $dir) | Out-Host }
    $have = & $git -C $dir rev-parse HEAD
    if ($have -ne $words[2]) {
        Run "Download of $name" $git @("-C", $dir, "fetch", "-q", "origin", $words[2]) | Out-Host
        Run "Choosing the version of $name" $git @("-C", $dir, "checkout", "-q", "--detach", $words[2]) | Out-Host
    }
    return $dir
}

$dbRuns = $false
try {
    New-Item -ItemType Directory -Force -Path $Folder | Out-Null
    $git = Need "git" "Install it from https://git-scm.com"
    $uv = Need "uv" "Install it from https://docs.astral.sh/uv"
    if (-not $NoFigures -and -not (Test-Path (Join-Path $PgBin "initdb.exe"))) {
        Say "PostgreSQL 16 is not in $PgBin, so Numbers and slides from your figures will be off. Everything else works."
        Say "To have them: install it from https://www.postgresql.org/download/windows and start this again, with -PgBin when it is in another folder."
        $NoFigures = $true
    }
    $ports = @($Port)
    if (-not $NoSlides) { $ports += $DeckPort }
    if (-not $NoFigures) { $ports += $GatePort, $FiguresPort, $AskPort, $DbPort }
    foreach ($one in $ports) {
        if (Get-NetTCPConnection -LocalPort $one -State Listen -ErrorAction SilentlyContinue) {
            throw "Port $one is already in use. Nothing was stopped. Close that program, or start this with -Port or -DeckPort and another number."
        }
    }

    Say "1 of 4: installing the app"
    $appEnv = Join-Path $Folder "app-env"
    $env:UV_PROJECT_ENVIRONMENT = $appEnv
    Run "Installing the app" $uv @("sync", "-q", "--frozen", "--extra", "scans", "--python", "3.11", "--project", $program)
    Remove-Item Env:UV_PROJECT_ENVIRONMENT
    $py = Join-Path $appEnv "Scripts\python.exe"

    if (-not $NoSlides) {
        Say "2 of 4: installing the slide maker"
        $deck = Get-Part "deck-engine"
        $deckEnv = Join-Path $Folder "deck-env"
        $deckPy = Join-Path $deckEnv "Scripts\python.exe"
        if (-not (Test-Path $deckPy)) { Run "Python for the slide maker" $uv @("venv", "-q", "--python", "3.13", $deckEnv) }
        Run "Installing the slide maker" $uv @("pip", "install", "-q", "-p", $deckPy, "-r", (Join-Path $deck "requirements.txt"))
    }

    if (-not $NoFigures) {
        Say "3 of 4: installing the business data"
        $dms = Get-Part "dms"
        $dmsEnv = Join-Path $Folder "dms-env"
        $dmsPy = Join-Path $dmsEnv "Scripts\python.exe"
        if (-not (Test-Path $dmsPy)) { Run "Python for the business data" $uv @("venv", "-q", "--python", "3.11", $dmsEnv) }
        Run "Installing the business data" $uv @("pip", "install", "-q", "-p", $dmsPy, "--require-hashes", "-r", (Join-Path $program "requirements\figures.lock.txt"))
    }

    Say "4 of 4: starting"
    $env:PYTHONUTF8 = "1"
    $env:LITELLM_LOCAL_MODEL_COST_MAP = "True"
    # The words that the parts show each other are made up at random at the first start, in this folder.
    $env:NETIE_BETWEEN = Join-Path $Folder "between"
    $env:NETIE_DATA = $Data
    if (-not $NoSlides) {
        $p = Start-Part "Slides" $deckPy @("-m", "deck_engine", "serve", "--host", "127.0.0.1", "--port", "$DeckPort") $deck
        Wait-For "Slides" "http://127.0.0.1:$DeckPort/health" $p 60
        $env:CREW_DECK_URL = "http://127.0.0.1:$DeckPort"
    }
    if (-not $NoFigures) {
        $env:NETIE_FIGURES = Join-Path $Folder "figures"
        $env:NETIE_DB_PORT = "$DbPort"
        $parts = Join-Path $program "CortexOS\crew\app_parts.py"
        [void](Start-Part "Database" $py @("-m", "CortexOS.crew.app_parts", "db", "--bin", "`"$PgBin`"", "--port", "$DbPort") $program)
        $dbRuns = $true
        $p = Start-Part "Gate" $py @("-m", "CortexOS.crew.app_parts", "engine", "--port", "$GatePort") $program
        Wait-For "Gate" "http://127.0.0.1:$GatePort/health" $p 120
        $env:DMS_HOME = $dms
        $env:PYTHONPATH = Join-Path $program "packages"
        $p = Start-Part "Figures" $dmsPy @("`"$parts`"", "figures", "--port", "$FiguresPort", "--engine", "$GatePort", "--door", "$AskPort") $dms
        Remove-Item Env:PYTHONPATH
        Wait-For "Figures" "http://127.0.0.1:$FiguresPort/health" $p 180
        $env:CREW_DMS_URL = "http://127.0.0.1:$FiguresPort"
        $env:CREW_FIGURES_DOOR = "$AskPort"
    }
    $dataDir = Join-Path $Folder $Data
    $env:CREW_DATA_DIR = $dataDir
    $env:CREW_AUDIENCE = "customer"
    $env:CREW_SIGNIN = "1"
    $env:CREW_ROUTINES = "1"
    $env:CREW_LIVE_PROBES = "0"
    $p = Start-Part "App" $py @("-m", "CortexOS.crew", "--host", "127.0.0.1", "--port", "$Port") $program
    Wait-For "App" "http://127.0.0.1:$Port/healthz" $p 120

    $codeFile = Join-Path $dataDir "signin-setup-code.txt"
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
    # The database is asked to close its files before everything is stopped. After a crash it repairs itself at the next start.
    if ($dbRuns) { cmd.exe /c "`"$(Join-Path $PgBin 'pg_ctl.exe')`" stop -D `"$(Join-Path $Folder 'figures\db')`" -m fast -w >nul 2>&1" }
    foreach ($p in $started) {
        if (-not $p.HasExited) { cmd.exe /c "taskkill /PID $($p.Id) /T /F >nul 2>&1" }
    }
}
