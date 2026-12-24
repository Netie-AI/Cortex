# Install the one Netie app

One thing to install, one address to open. The app is at `/app`, port 8020. Hidden beside it run the slide maker and the business
data, which works out the figures for Numbers, slides and workbooks. A key vault (OpenVault) can run beside them too. No other
computer can reach any of these.

You need read access to the three code repositories, and a computer with 4 GB of free memory and 7 GB of free disk.

**The figures need an AI model.** It finds out which of the company's tables answer which question. The sums are done by the database,
over all rows, and after that a page of figures costs nothing. Without a model the files are still read and cleaned, Files and Tables
work, and Numbers says why it is empty. See AI key.

The computer must have an Intel or AMD processor (`uname -m` says `x86_64`). The image is not made for ARM.

| You have | Use |
|---|---|
| A NAS or server with Docker | A |
| A Windows laptop, no Docker | B |
| A Linux computer, no Docker | C |

## A. Docker or a NAS

1. Get the code, the three parts beside each other. The second and the third must be at these versions.

       git clone https://github.com/Netie-AI/Cortex netie
       git clone https://github.com/Netie-AI/deck-engine deck-engine
       git -C deck-engine checkout --detach 46d474b1c71018f40113e22dcab2de428a6a9748
       git clone https://github.com/Netie-AI/dms dms
       git -C dms checkout --detach a55d41b00ce8d8932e88460e9a4bd44960095728
       cd netie

2. Make the folder for backups. The app runs as user 1200, so that user must own it.

       mkdir -p netie-backups && sudo chown 1200:1200 netie-backups && sudo chmod 700 netie-backups

3. Name the version. This writes a file `.env`. It holds settings, never a key.

       printf 'NETIE_TAG=%s\nNETIE_REVISION=%s\n' "$(git rev-parse HEAD)" "$(git rev-parse HEAD)" > .env

4. Build and start.

       docker compose -f compose.app.yml up -d --build

5. Read the setup code. It changes at every start, until there is an owner.

       docker compose -f compose.app.yml logs app | grep "setup code" | tail -1

6. Open `http://127.0.0.1:8020/app` on that computer, type the code, your name, email and a password of 12 characters or more.
   You are the owner now.
7. Press **Set up**, say the company's name and drop in its files. The place for its data is made by itself: there is no id to set.

From another computer, before the port is open: `ssh -L 8020:127.0.0.1:8020 <server>`, then the same address.

### Open it to the office

1. Become the owner first (step 6). Before that nobody can get in without the code, but the page is there to see.
2. Put the address that this computer has in the office network into `.env`, for example `NETIE_BIND=192.0.2.10`.
3. Run step 4 again. People open `http://192.0.2.10:8020/app`. Invite them on the Team page: each link works once.
4. An address with `http` is not encrypted. Somebody in the same network could read a password. For daily work put a proxy with
   `https` in front, or use a private network such as Tailscale. Then set in `.env`: `CREW_HOSTS` to the name people type, and
   `CREW_TRUSTED_PROXY` to the address the proxy comes from.
5. Never forward this port from the internet router.

### Back up

Also while people work. It is one command in two halves: the first copies the figures, the second packs everything into one file in
`netie-backups` and reads it back before it says that it is whole.

    docker compose -f compose.app.yml exec figures python /start/app_parts.py save && docker compose -f compose.app.yml exec app python -m CortexOS.crew.care_backup make --to /backup

Copy it to another disk. It holds everything the company has, so keep it as safe as the app. The vault is not in it: see AI key.
Of the business data everything is in it but the list of the yeses that were asked for (`engine/ops.db`).

### Restore

1. Put the copy into a new folder. This never writes over what is there. Choose a name of small letters and digits, here `restored-1`.

       docker compose -f compose.app.yml exec app python -m CortexOS.crew.care_backup restore /backup/<file>.zip --data /data/restored-1

2. Put `NETIE_DATA=restored-1` into `.env`.
3. `docker compose -f compose.app.yml up -d`. At this start the figures get a database of their own under the new name. That takes
   some seconds more.

The former data stays in `/data/crew`, and its figures too. To go back to it, take the line out of `.env` and do step 3 again.

### Update

1. Make a backup.
2. Write down the two lines of `.env` that name the version. They are the way back.
3. `git fetch origin && git checkout --detach <new version>`. If `docs/INSTALL_ONE_APP.md` names another version of deck-engine or
   dms, check that one out too.
4. Put the new version into the two lines of `.env`. `git rev-parse HEAD` shows it.
5. `docker compose -f compose.app.yml up -d --build`. The new version takes the old data as it is.
6. Open Care. It shows the version. Look at Files, Tables and Customers.

**The way back:** put the two old lines into `.env` and run `docker compose -f compose.app.yml up -d` without `--build`. If a page
of the old version then fails, restore the backup of step 1. After an update of dms always restore it: an older dms cannot read a newer
database. What was typed in after that backup is lost.

### AI key

The app works without one. Numbers, helpers and Ask then say that no AI model is connected. One key is enough for all of them: the
business data asks the model through the app and never sees the key.

A key is kept in OpenVault and nowhere else. Nobody types it into a file, a command or a chat.

1. OpenVault must be a version with the Vault page's part in it (`/api/consumer/state`). On 24 December 2026 that is a draft,
   OpenVault pull request 247, and not in its `main`. With an older one the app says "this OpenVault is too old".
2. Get OpenVault beside the other two folders, as `openvault`. Then:

       docker compose -f compose.app.yml --profile vault up -d --build

3. In the app open **Vault** and press the button to join. It shows a code. The link there does not open from a container, so
   say yes with this instead, on the computer where Docker runs:

       docker compose -f compose.app.yml exec -T vault python - <the code> < scripts/app/vault_yes.py

4. Add the AI key on the Vault page.

One computer has one vault. Where OpenVault already runs in a container, do not start a second one: the notes at the top of
`compose.app.yml` say how to join it.

The vault has a volume of its own, `netie-app_vault`. Copy it only while the vault is stopped.

## B. A Windows laptop, no Docker

**Not verified on Windows yet.** The script was read by a parser and its commands were run one by one on Linux.

1. Install [git](https://git-scm.com) and [uv](https://docs.astral.sh/uv). Edge, which Windows has, makes the slides. For the figures
   install [PostgreSQL 16](https://www.postgresql.org/download/windows). Only its programs are used: the app has a database of its
   own in its folder. Without it everything but Numbers and slides from them works, and the window says so.
2. Get the code: `git clone https://github.com/Netie-AI/Cortex netie`
3. Start it:

       powershell -NoProfile -ExecutionPolicy Bypass -File netie\scripts\laptop\start-netie-app.ps1

4. The black window shows the setup code, and the browser opens the app. Become the owner.
5. Enter in the black window stops it.

It listens on this laptop only. Everything is in `%USERPROFILE%\NetieApp`, the company's data in `data` and `figures` inside it. If a port is
taken it stops nothing and says so: add `-Port 8021`, or the one it names (`-GatePort`, `-FiguresPort`, `-AskPort`, `-DbPort`).
`-NoSlides` leaves the slide maker out, `-NoFigures` the business data. Do not start it as administrator: PostgreSQL refuses that.

Back up, also while it runs:

    cd netie
    $app = "$env:USERPROFILE\NetieApp"; $env:NETIE_BETWEEN = "$app\between"; $env:NETIE_FIGURES = "$app\figures"; $env:NETIE_DATA = "data"; $env:NETIE_DB_PORT = "8014"
    & "$app\dms-env\Scripts\python.exe" CortexOS\crew\app_parts.py save
    & "$app\app-env\Scripts\python.exe" -m CortexOS.crew.care_backup make --data "$app\data" --to D:\

Restore: stop the app. In a window with the same first two lines run the last one with `restore <file> --data "$app\restored-1"`. Then
start with `-Data restored-1`. The former data stays where it is. Update: stop, back up, `git fetch origin`, `git checkout --detach <new version>`, start again.

OpenVault runs by itself on the laptop at `http://127.0.0.1:5000`, and the app finds it there. Join it on the Vault page. That the
link there opens was not tried on Windows.

## C. A Linux computer, no Docker

The five service files were not started by systemd yet. Their commands were run by hand.

1. Get the code and the packages. The versions and hashes come from `uv.lock`.

       sudo git clone https://github.com/Netie-AI/Cortex /opt/cortex
       cd /opt/cortex && sudo UV_PYTHON_INSTALL_DIR=/opt/python uv sync --frozen --extra scans --python 3.11

2. The slide maker:

       sudo git clone https://github.com/Netie-AI/deck-engine /opt/deck-engine
       cd /opt/deck-engine && sudo git checkout --detach 46d474b1c71018f40113e22dcab2de428a6a9748
       sudo UV_PYTHON_INSTALL_DIR=/opt/python uv venv --python 3.13 .venv
       sudo uv pip install -p .venv/bin/python -r requirements.txt
       sudo PLAYWRIGHT_BROWSERS_PATH=/opt/deck-engine/.browsers .venv/bin/python -m playwright install --with-deps chromium

3. The business data. PostgreSQL is only used for its programs: the app has a database of its own, with no port. If the version here is
   not 16, change the path in `netie-figures-db.service`.

       sudo apt install postgresql-16
       sudo git clone https://github.com/Netie-AI/dms /opt/dms
       cd /opt/dms && sudo git checkout --detach a55d41b00ce8d8932e88460e9a4bd44960095728
       sudo UV_PYTHON_INSTALL_DIR=/opt/python uv venv --python 3.11 .venv
       sudo uv pip install -p .venv/bin/python --require-hashes -r /opt/cortex/requirements/figures.lock.txt

4. Two accounts that can sign in nowhere, the settings, and the words that the parts show each other:

       sudo useradd --system --shell /usr/sbin/nologin cortex-crew
       sudo useradd --system --shell /usr/sbin/nologin netie-deck
       sudo install -d -m 700 /etc/cortex-crew
       printf '%s\n' CREW_AUDIENCE=customer CREW_SIGNIN=1 CREW_ROUTINES=1 CREW_LIVE_PROBES=0 LITELLM_LOCAL_MODEL_COST_MAP=True CREW_DECK_URL=http://127.0.0.1:8790 CREW_DMS_URL=http://127.0.0.1:8012 CREW_FIGURES_DOOR=8013 NETIE_BETWEEN=/var/lib/netie-between | sudo install -m 600 /dev/stdin /etc/cortex-crew/crew.env
       sudo install -d -m 700 -o cortex-crew -g cortex-crew /var/lib/netie-between
       cd /opt/cortex && sudo -u cortex-crew NETIE_BETWEEN=/var/lib/netie-between .venv/bin/python -m CortexOS.crew.app_parts keys

5. Start them, now and after every restart of the computer:

       cd /opt/cortex/scripts/linux && sudo install -m 644 cortex-crew.service netie-deck.service netie-figures-db.service netie-gate.service netie-figures.service /etc/systemd/system/
       sudo systemctl daemon-reload
       sudo systemctl enable --now netie-figures-db netie-gate netie-figures netie-deck cortex-crew
       curl -fsS http://127.0.0.1:8020/healthz

6. The setup code: `sudo cat /var/lib/cortex-crew/signin-setup-code.txt`. Then open `http://127.0.0.1:8020/app`.

Back up, also while people work, into a folder that `cortex-crew` may write to:

       cd /opt/cortex && sudo -u cortex-crew env NETIE_BETWEEN=/var/lib/netie-between NETIE_FIGURES=/var/lib/netie-figures sh -c '/opt/dms/.venv/bin/python CortexOS/crew/app_parts.py save && .venv/bin/python -m CortexOS.crew.care_backup make --data /var/lib/cortex-crew --to /backup'

Restore, update and way back: `CortexOS/crew/care_guide/guide-06-backup.md` and `guide-07-update.md`, with `uv sync` as in
step 1 in place of `uv pip install`. Add `--figures restored-1` to the restore, with the same `NETIE_BETWEEN`, write `NETIE_DATA=restored-1`
into `/etc/cortex-crew/parts.env`, and start the services again.

The service listens on this computer only. For an office network put a proxy with `https` in front of it.

## When something is wrong

| You see | Do this |
|---|---|
| "The deck maker does not answer now" | `docker compose -f compose.app.yml up -d deck`. Everything else goes on working |
| "The business data does not answer now" | `docker compose -f compose.app.yml up -d figures gate figures-db`, then `logs figures`. Everything else goes on working |
| "The business data does not know this company" | Set up, then **Load my data again**. The files are still kept there |
| "No AI model is connected, and the figures are worked out with one" | See AI key |
| "This is not a name Netie answers to" | Add the name to `CREW_HOSTS` |
| The owner forgot the password | `docker compose -f compose.app.yml exec app python -m CortexOS.crew.signin owner-link --address <address people open>` |
| "Netie cannot write to its folder" | The folder must belong to user 1200 |
| "Too many tries" for everyone | Behind Docker Desktop all people seem to come from one place. Wait five minutes |
