# Back up and restore

Everything of the company in Crew is in `CREW_DATA_DIR`. The loaded tables are in DMS. Where DMS runs hidden
beside the app (`docs/INSTALL_ONE_APP.md`), `scripts/app/figures.py save` first copies them and the backup below takes that copy along: the command is
in that page. A DMS that somebody runs by itself needs a backup of its own.

Back up, also while Crew runs:

       .venv/bin/python -m CortexOS.crew.care_backup make --data <the data folder> --to /backup/netie-2026-12-22.zip

The databases are copied with SQLite's own backup, so the copy is whole even when somebody is working. It reads the copy back and
compares every file before it says that it is done. Do not copy the folder with `cp` or a sync program while Crew runs: a database
can then be cut in the middle.

**The copy holds the saved keys and everything else.** Keep it as safe as the folder: another disk, and only for the people
who may see the company's data.

Read a copy again later, without changing anything:

       .venv/bin/python -m CortexOS.crew.care_backup check /backup/netie-2026-12-22.zip

Restore:

1. Stop Crew.
2. Put the copy into a new folder. It refuses a folder that has something in it, so it can never write over good data.

       .venv/bin/python -m CortexOS.crew.care_backup restore /backup/netie-2026-12-22.zip --data /srv/netie/data-new

3. Give the folder to the user that runs Crew.
4. Point `CREW_DATA_DIR` at it. The service in `scripts/linux` always uses `/var/lib/cortex-crew`: there, move the old folder
   away and restore into that name.
5. Start Crew, open Customers and Care, and look.
6. Keep the old folder until the company has worked with the new one for a day.

A backup that was never restored is only a hope. Do steps 2 and 5 once with a copy of Crew on another port.
