# Install on a Windows laptop

This is for one person on one computer, with desktop control. It needs git, uv, Node and the Claude command line, signed in
once. The first run takes about ten minutes.

1. Copy `scripts/laptop/Start-Netie-Crew.cmd` to the desktop and double-click it. It holds the same script as
   `scripts/laptop/start-netie-crew.ps1`.
2. It gets Cortex, the model service and Pointer from their `main` branches, installs them, and starts four programs:
   Cortex on 8010, the model service on 8092, Pointer on 18010 and Crew on 8021. All listen on this computer only.
3. The browser opens `http://127.0.0.1:8021/app`.
4. Close with Enter in the black window. That stops all four.

Everything is in `%USERPROFILE%\NetieCrew`. Set `NETIE_CREW_FOLDER` to use another folder. The company's data is in `data`
inside it. `start.log` says how far a start got. Each part has its own `.log` and `.log.err` there.

| It says | Do this |
|---|---|
| `git is missing`, `uv is missing`, `npm.cmd is missing`, `claude is missing` | Install the one it names, open a new window, start again |
| `Port 8010 is already in use` | Another copy is open. Close it, then start again |
| `Crew did not start` | Read the last lines of `Crew.log.err` |

To start without getting new code, run the script itself:

       powershell -NoProfile -ExecutionPolicy Bypass -File scripts\laptop\start-netie-crew.ps1 -NoUpdate

The Claude plan behind that model service is for the owner's own machine. A customer uses their own key.
