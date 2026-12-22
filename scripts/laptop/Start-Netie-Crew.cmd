@echo off
rem One file: Windows runs these lines, and PowerShell runs what is below the marker.
powershell -NoProfile -ExecutionPolicy Bypass -Command "& ([scriptblock]::Create(([IO.File]::ReadAllText('%~f0') -split '(?m)^#PS-BELOW#', 2)[1]))"
exit /b
#PS-BELOW#
# Start Netie Crew, Cortex and Pointer on this Windows computer, for one person to use here.
# Everything listens on 127.0.0.1 only. Close this window to stop it all.
# Needs git, uv, Node and the Claude command line (signed in). First run takes about 10 minutes.
# Set NETIE_CREW_FOLDER to keep everything in another folder. start.log there says how far it got.
param([string]$Folder = $(if ($env:NETIE_CREW_FOLDER) { $env:NETIE_CREW_FOLDER } else { Join-Path $env:USERPROFILE "NetieCrew" }), [switch]$NoUpdate)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
# A list, not an array: the one-file version runs as a block, where $script: names do not exist.
$started = New-Object System.Collections.ArrayList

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
function Get-Code($name, $url, $branch) {
    $dir = Join-Path $Folder $name
    if (-not (Test-Path (Join-Path $dir ".git"))) {
        Run "Download of $name" "git" @("clone", "-q", "--depth", "1", "-b", $branch, $url, $dir)
    } elseif (-not $NoUpdate) {
        Run "Update of $name" "git" @("-C", $dir, "fetch", "-q", "--depth", "1", "origin", $branch)
        Run "Update of $name" "git" @("-C", $dir, "reset", "-q", "--hard", "FETCH_HEAD")
    }
    return $dir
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
    $npm = Need "npm.cmd" "Install Node from https://nodejs.org"
    # npm also installs a claude.ps1, which another program cannot start.
    $claude = Get-Command claude -All -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -match "\.(exe|cmd)$" } | Select-Object -First 1 -ExpandProperty Source
    if (-not $claude) { throw "claude is missing. Install Claude Code and sign in once." }
    # Left over from a run that was cut off. Only programs that live in this folder are ours to stop.
    $home1 = (Resolve-Path $Folder).Path.TrimEnd("\") + "\"
    Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith($home1, [StringComparison]::OrdinalIgnoreCase)
    } | ForEach-Object { cmd.exe /c "taskkill /PID $($_.ProcessId) /T /F >nul 2>&1" }
    foreach ($port in 8010, 8021, 8092, 18010) {
        if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
            throw "Port $port is already in use. Close the other Cortex, Crew or Pointer first."
        }
    }

    Say "1 of 4: getting the code"
    $cortex = Get-Code "Cortex" "https://github.com/Netie-AI/Cortex" "claude/crew-live"
    $dms = Get-Code "Shim" "https://github.com/Netie-AI/dms" "main"
    $pointer = Get-Code "Pointer" "https://github.com/Netie-AI/Pointer" "main"

    Say "2 of 4: installing"
    $py = Join-Path $cortex ".venv\Scripts\python.exe"
    if (-not (Test-Path $py)) { Run "Python setup" $uv @("venv", "-q", "--python", "3.12", (Join-Path $cortex ".venv")) }
    Run "Python packages" $uv @("pip", "install", "-q", "-p", $py, "-e", $cortex)
    if (-not (Test-Path (Join-Path $pointer "node_modules\electron"))) {
        Push-Location $pointer
        try { Run "Pointer packages" $npm @("ci", "--no-audit", "--no-fund") } finally { Pop-Location }
    }

    Say "3 of 4: starting"
    # A new key every time, known only to Cortex and Pointer.
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $key = ($bytes | ForEach-Object { $_.ToString("x2") }) -join ""
    $env:PACK = "dms"
    $env:DMS_API_KEYS = "viewer:$key"
    $p = Start-Part "Cortex" $py @("-m", "uvicorn", "CortexOS.api.main:app", "--host", "127.0.0.1", "--port", "8010") $cortex
    Wait-For "Cortex" "http://127.0.0.1:8010/health" $p 120
    Remove-Item Env:DMS_API_KEYS

    $env:CLI_SHIM_AGENT = "1"
    $env:CLI_SHIM_CLAUDE = $claude
    $p = Start-Part "Shim" $py @("`"$(Join-Path $dms "tools\cli_shim\server.py")`"", "--port", "8092", "--timeout", "170") $dms
    Wait-For "Shim" "http://127.0.0.1:8092/health" $p 30

    $env:NETIE_CORTEX_KEY = $key
    $p = Start-Part "Pointer" $npm @("start") $pointer
    Wait-For "Pointer" "http://127.0.0.1:18010/" $p 90
    Remove-Item Env:NETIE_CORTEX_KEY

    $env:CREW_DATA_DIR = Join-Path $Folder "data"
    $env:CREW_AUDIENCE = "customer"; $env:CREW_ROUTINES = "1"; $env:CORTEX_COMPUTER_CONTROL = "1"
    $env:CREW_DEMO_DIRECT = "1"; $env:CREW_OPENVAULT = "0"; $env:CREW_ALLOW_OLLAMA = "0"; $env:CREW_LIVE_PROBES = "0"
    $env:CREW_PROVIDER = "openai-compatible"; $env:CREW_OPENAI_BASE_URL = "http://127.0.0.1:8092/v1"
    $env:CREW_OPENAI_MODEL = "claude"; $env:OPENAI_API_KEY = "local-shim"
    $p = Start-Part "Crew" $py @("-m", "CortexOS.crew.server", "--port", "8021") $cortex
    Wait-For "Crew" "http://127.0.0.1:8021/crew/bots/status" $p 90
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8021/crew/mcp/pointer/arm" -ContentType "application/json" -Body '{"armed":true}' | Out-Null

    Say "4 of 4: ready. Your helper shows every step and waits for your yes before it clicks."
    Start-Process "http://127.0.0.1:8021/app"
    Read-Host "Press Enter here to stop everything"
} catch {
    Say "STOPPED: $($_.Exception.Message)"
    Read-Host "Press Enter to close"
} finally {
    foreach ($p in $started) {
        if (-not $p.HasExited) { cmd.exe /c "taskkill /PID $($p.Id) /T /F >nul 2>&1" }
    }
}
