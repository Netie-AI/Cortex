# Handover: put the one Netie app on the NAS and the laptop

For the session that works on those two machines. The steps for everybody are in `docs/INSTALL_ONE_APP.md`; this page is only what is
different where other things already run. Do the parts in order. Stop at the first thing that is not as written here, and say so.

## Rules

1. Look first. Write nothing before part 1 is done.
2. The new app gets its own folder, its own names (`netie-app-...`) and its own port. Never stop, remove, rename, update or restart
   a container that is already there. No `docker system prune`, no `down -v`.
3. Never ask for a key and never put one in a file, a command or a message. The owner types it on the Vault page.
4. The port stays on `127.0.0.1` until the owner has an account and has said yes to opening it.
5. What was not seen working is "Not verified" in your report.

## 1. Read the state of the NAS (changes nothing)

    uname -m                      # must be x86_64: the lock file and the image are made for that
    docker version --format '{{.Server.Version}}'; docker compose version
    docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
    docker inspect -f '{{.Name}} net={{.HostConfig.NetworkMode}} restart={{.HostConfig.RestartPolicy.Name}}' $(docker ps -aq)
    docker volume ls; df -h; free -m
    ss -ltnp 2>/dev/null || netstat -ltnp

Write down:

- whether a container is already called `netie-app-...` or a volume `netie-app_data`. If so, stop and ask.
- a free port on the NAS, for example 8031. Do not take 8020 when an older Crew may use it.
- whether OpenVault runs, in which container, and in whose network. `net=container:<id>` means the network of that container.
  Its version matters: only one with `/api/consumer/state` works with the Vault page. Look, with no key in it:

      docker exec <vault container> python -c "import urllib.request as u;print(u.urlopen(u.Request('http://127.0.0.1:5000/api/consumer/state',b'{}',{'content-type':'application/json'})).status)"

  401 is good: the door is there and asks for a pass. 404 is an older version.
- where an older Crew keeps its data (`docker inspect -f '{{json .Mounts}}' <crew container>`).

If `docker compose` is missing, stop and ask how the owner wants it installed.

## 2. Back up what is there

An older Crew that has the backup command, while it runs:

    docker exec <crew container> python -m CortexOS.crew.care_backup make --data <its data folder> --to /tmp/before.zip
    docker cp <crew container>:/tmp/before.zip <a folder outside every container>/
    docker exec <crew container> rm /tmp/before.zip

Check that the printed line says "read back and is whole". Without that command, copy its data folder only while it is stopped, and
stopping it is the owner's decision.

## 3. Install beside it

1. Follow part A, steps 1 to 3, of `docs/INSTALL_ONE_APP.md`, in a new folder. If the disk of the NAS has a place for apps, use it.
2. Before the first start add to `.env`: `NETIE_PORT=8031`, or the free port that you wrote down.
3. See what would run, then run it:

       docker compose -f compose.app.yml config | grep -E 'host_ip|published|network_mode|source'
       docker compose -f compose.app.yml up -d --build
       docker compose -f compose.app.yml ps
       curl -fsS http://127.0.0.1:8031/healthz

   `host_ip` must be `127.0.0.1`, once. The first build takes some minutes and about 7 GB. `ps` must show `app`, `figures`, `gate` and
   `figures-db` as healthy within two minutes. An older DMS that runs on the NAS is not touched and not used.
4. Run the `docker ps` of part 1 again. Every container of before must be there, with an uptime that went on.
5. The owner opens it through `ssh -L 8031:127.0.0.1:8031 <NAS>` and becomes the owner with the setup code. Give the code to the owner
   only. It changes at every start until it is used.

## 4. The vault

One computer has one vault. Where one runs already, do not use `--profile vault`. The app has to join the network the vault listens in:

    NETIE_NETWORK=container:<the container that owns that network>
    NETIE_INSIDE_PORT=8031
    NETIE_DECK_PORT=8791

These ports, and 8011, 8012 and 8013 for the business data, must be free **inside that network**: `docker exec <container> cat
/proc/net/tcp` shows them in hexadecimal (8031 is `1F5F`). `NETIE_GATE_PORT`, `NETIE_FIGURES_PORT` and `NETIE_ASK_PORT` change the three.
Joining changes nothing about that container. But the app is then reachable at every address that network has, on
`NETIE_INSIDE_PORT`, also from the office or the private network, and no longer on the NAS's own `127.0.0.1`. So do this only after part 3,
when there is an owner. When that container was restarted or made anew, run `up -d --force-recreate` for this app again.

If the vault there is too old for the Vault page, leave it as it is. The app then runs without AI, and says so. Updating that vault is
a decision of its own: it holds real keys.

Joining on the Vault page: the link does not open in a browser from a container. Say yes with
`docker exec -i <vault container> python - <the code> < scripts/app/vault_yes.py`.

## 5. Bring the older Crew's data over, if the owner wants it

Never point the new app at the old folder: two programs on one database. Use the copy of part 2.

1. Put `before.zip` into `netie-backups`, readable for user 1200.
2. Follow "Restore" in `docs/INSTALL_ONE_APP.md`, with a new name.
3. The older Crew goes on as it was. What is typed there from now on does not come over.
4. The figures of an older DMS do not come over. Numbers then says that the business data does not know this company. Open **Set up** and
   press **Load my data again**: the files are in the copy, and the figures are worked out anew. That needs the AI model.

## 6. The Home launcher

Every new app on the NAS is entered in the owner's launcher list, `home/apps.json` in the owner's history repository, branch
`tracker-v2`, **in the same commit that deploys it**. Copy the form of the entry beside it: name, address with the new port and `/app`, and
its health address `/healthz`. Push, then open Home and press the entry.

## 7. The way back

    docker compose -f compose.app.yml down

This takes away only the containers of the new app. Its data stays in the volumes `netie-app_data`, `netie-app_figures`,
`netie-app_figures-db` and `netie-app_between`. Then take the entry out of
`home/apps.json`. Going back to an older version of the app itself: "The way back" under Update in `docs/INSTALL_ONE_APP.md`.

## 8. The laptop

Part B of `docs/INSTALL_ONE_APP.md`. First look at what listens on 8011 to 8014, 8020, 8790 and 5000: `Get-NetTCPConnection -State Listen`. An older
start script on that machine stops programs in its own folder at a start, so do not use the same folder. If 8020 is taken, use `-Port 8031`.

## Tried, and not tried

Tried on a Linux machine, x86_64, on 24 December 2026, from a fresh copy of the code, with made-up files:

- The app's image was built with its packages new from the index (107 seconds, 1.5 GB) and run from `compose.app.yml`, with a small
  stand-in for the slide maker. Healthy after about 6 seconds. Memory: 116 MB after the start, 217 MB after reading six files and a photo.
- First owner, a second person, English and Chinese files, tables to Excel, a scan and a photo read with no internet at all.
- A crash of the app and three restarts of Docker: everything came back. Backup, restore into a new folder, update, and the way back.
- The office address: only the app's port answered there. Joining the network of another container that plays the vault.
- Without Docker: the same steps as user 1200, who could write to the data folder only, with the real slide maker beside it. That one
  started and answered, but could not draw.
- Data made by `main` at `a419d6d`: the new version opened it with every row there, and `main` could open it again afterwards.

- The business data, in containers and built new from the index (57 seconds, 1.1 GB): from made-up files in English and Chinese to figures,
  slides, an Excel file and a forecast, in a browser with sign-in on. Each number in the slides and the Excel file was held against the
  source files, worked out apart: all were right. The model was the stand-in (`tests/stand_in_model.py`), which is no AI.
  Its slides were made by the real slide maker, started by hand in the same network.
- Its hidden ports did not answer from outside. Killed hard, and Docker started again: the figures were there. Backup with the two halves
  of the one command, restore under a new name, and back.
- Memory at rest, in containers: app 118 MB, business data 133 MB, gate 68 MB, its database 47 MB. The slide maker adds about 90 MB. After
  the work above the app stood at 294 MB and the business data at 164 MB.
- Without Docker: the three commands of the new services as an account that is not root, with a database of its own without a port,
  and once more with a port and a password as Windows does it.

| What only these machines can show | How | State |
|---|---|---|
| A real AI key, saved in the vault, answers in Ask and for a helper | Vault page, then a question about a file | Not verified |
| Figures worked out by a real AI model, and compared with the company's own papers | Set up, Numbers, then three figures by hand | Not verified |
| A coding job with the company's own Cursor key (`CREW_CURSOR_JOBS=1`) | One small job, one yes | Not verified |
| The app's image built on the NAS | Part 3 | Not verified there. Built and run elsewhere |
| The slide maker's image built from this compose file | Part 3 | Not verified. Debian's package servers could not be reached in the test |
| A real slide deck from the app, with the slide maker's own image | Numbers, make slides, open the file | Not verified with that image. With the slide maker from its checkout: made, opened and looked at |
| OpenVault's image in this compose file | `--profile vault`, only where no vault runs | Not verified. The join was tried with OpenVault pull request 247, not in a container |
| The Windows script, start to stop, now also with PostgreSQL 16 and the business data | Part 8 | Not verified. Read by a parser |
| The join link on the laptop's Vault page | Press it | Not verified |
| The five services under systemd | Part C on a Linux machine | Not verified |
| A phone on the office network: sign in, read a file, photo to table | `NETIE_BIND`, after the owner's yes | Not verified |
| `https` in front (Tailscale or a proxy), with `CREW_TRUSTED_PROXY` | Sign in from the phone over `https` | Not verified |
| After a restart of the NAS all containers come back | At the next planned restart | Not verified there |
| The entry in Home | Part 6 | Not verified |
| A file of a real scanner, in English and Chinese | Files, read | Not verified |
