# PowerShell popup owner -- estate watchdog vs Claude.app

Keywords: powershell, popup, NetieEstate24x7, estate-watchdog, night_watch, plane-4, Claude.app, CREATE_NO_WINDOW, backstage, /v1/stage

Main idea: Bare `powershell.exe` taps every few seconds are Claude.app NodeService
children (empty cmdline, leaked). Plane 4's `NetieEstate24x7` also spawned a nested
visible powershell.exe every 15 min via `Start-Process` without CreateNoWindow, and
night_watch used WindowStyle Minimized for Crew/OpenVault. Docker Desktop GUI was
auto-started. Fix: CreateNoWindow backstage launchers, no Docker popup, Control
GET /v1/stage plus Cortex `/cortex/control/` and Crew Control tab. Do not kill :8020.

cite: distill none. Live WMI 2026-09-06: claude.exe pid 27320 parented 10 bare powershell.exe.
Scheduled task `\NetieEstate24x7` -> `D:\Netie\Internal\Agents\estate-watchdog.ps1`
which invoked `powershell.exe -File D:\Cortex\scripts\night_watch.ps1`.
