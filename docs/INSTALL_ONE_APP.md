# Install the one Netie app

One thing to install, one address to open. The app is at `/app`, port 8020. The slide maker runs hidden beside it. A key vault
(OpenVault) can run beside it too. No other computer can reach those two.

You need read access to the two code repositories, and a computer with 4 GB of free memory and 5 GB of free disk.

The computer must have an Intel or AMD processor (`uname -m` says `x86_64`). The image is not made for ARM.

| You have | Use |
|---|---|
| A NAS or server with Docker | A |
| A Windows laptop, no Docker | B |
| A Linux computer, no Docker | C |

## A. Docker or a NAS

1. Get the code, both parts beside each other. The second one must be at this version.

       git clone https://github.com/Netie-AI/Cortex netie
       git clone https://github.com/Netie-AI/deck-engine deck-engine
       git -C deck-engine checkout --detach 46d474b1c71018f40113e22dcab2de428a6a9748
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

Also while people work. The file lands in `netie-backups`, and is read back before it says that it is whole.

    docker compose -f compose.app.yml exec app python -m CortexOS.crew.care_backup make --to /backup

Copy it to another disk. It holds everything the company has, so keep it as safe as the app. The vault is not in it: see AI key.

### Restore

1. Put the copy into a new folder. This never writes over what is there. Choose a name, here `restored-1`.

       docker compose -f compose.app.yml exec app python -m CortexOS.crew.care_backup restore /backup/<file>.zip --data /data/restored-1

2. Put `NETIE_DATA=restored-1` into `.env`.
3. `docker compose -f compose.app.yml up -d`

The former data stays in `/data/crew`. To go back to it, take the line out of `.env` and do step 3 again.

### Update

1. Make a backup.
2. Write down the two lines of `.env` that name the version. They are the way back.
3. `git fetch origin && git checkout --detach <new version>`. If `docs/INSTALL_ONE_APP.md` names another deck-engine version,
   check that one out too.
4. Put the new version into the two lines of `.env`. `git rev-parse HEAD` shows it.
5. `docker compose -f compose.app.yml up -d --build`. The new version takes the old data as it is.
6. Open Care. It shows the version. Look at Files, Tables and Customers.

**The way back:** put the two old lines into `.env` and run `docker compose -f compose.app.yml up -d` without `--build`. If a page
of the old version then fails, restore the backup of step 1. What was typed in after that backup is lost.

### AI key

The app works without one. Helpers and Ask then say that no AI model is connected.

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

1. Install [git](https://git-scm.com) and [uv](https://docs.astral.sh/uv). Edge, which Windows has, makes the slides.
2. Get the code: `git clone https://github.com/Netie-AI/Cortex netie`
3. Start it:

       powershell -NoProfile -ExecutionPolicy Bypass -File netie\scripts\laptop\start-netie-app.ps1

4. The black window shows the setup code, and the browser opens the app. Become the owner.
5. Enter in the black window stops it.

It listens on this laptop only. Everything is in `%USERPROFILE%\NetieApp`, the company's data in `data` inside it. If port 8020 is
taken it stops nothing and says so: add `-Port 8021`. `-NoSlides` leaves the slide maker out.

Back up, also while it runs:

    cd netie
    & "$env:USERPROFILE\NetieApp\app-env\Scripts\python.exe" -m CortexOS.crew.care_backup make --data "$env:USERPROFILE\NetieApp\data" --to D:\

Restore: stop the app, run `restore <file> --data <a new folder>` the same way, rename the old `data`, and give the new folder that
name. Update: stop, back up, `git fetch origin`, `git checkout --detach <new version>`, start again.

OpenVault runs by itself on the laptop at `http://127.0.0.1:5000`, and the app finds it there. Join it on the Vault page. That the
link there opens was not tried on Windows.

## C. A Linux computer, no Docker

The two service files were not started by systemd yet. Their commands were run by hand.

1. Get the code and the packages. The versions and hashes come from `uv.lock`.

       sudo git clone https://github.com/Netie-AI/Cortex /opt/cortex
       cd /opt/cortex && sudo UV_PYTHON_INSTALL_DIR=/opt/python uv sync --frozen --extra scans --python 3.11

2. The slide maker:

       sudo git clone https://github.com/Netie-AI/deck-engine /opt/deck-engine
       cd /opt/deck-engine && sudo git checkout --detach 46d474b1c71018f40113e22dcab2de428a6a9748
       sudo UV_PYTHON_INSTALL_DIR=/opt/python uv venv --python 3.13 .venv
       sudo uv pip install -p .venv/bin/python -r requirements.txt
       sudo PLAYWRIGHT_BROWSERS_PATH=/opt/deck-engine/.browsers .venv/bin/python -m playwright install --with-deps chromium

3. Two accounts that can sign in nowhere, and the settings:

       sudo useradd --system --shell /usr/sbin/nologin cortex-crew
       sudo useradd --system --shell /usr/sbin/nologin netie-deck
       sudo install -d -m 700 /etc/cortex-crew
       printf '%s\n' CREW_AUDIENCE=customer CREW_SIGNIN=1 CREW_ROUTINES=1 CREW_LIVE_PROBES=0 LITELLM_LOCAL_MODEL_COST_MAP=True CREW_DECK_URL=http://127.0.0.1:8790 | sudo install -m 600 /dev/stdin /etc/cortex-crew/crew.env

4. Start both, now and after every restart of the computer:

       sudo install -m 644 /opt/cortex/scripts/linux/cortex-crew.service /opt/cortex/scripts/linux/netie-deck.service /etc/systemd/system/
       sudo systemctl daemon-reload
       sudo systemctl enable --now netie-deck cortex-crew
       curl -fsS http://127.0.0.1:8020/healthz

5. The setup code: `sudo cat /var/lib/cortex-crew/signin-setup-code.txt`. Then open `http://127.0.0.1:8020/app`.

Back up, restore, update and way back: `CortexOS/crew/care_guide/guide-06-backup.md` and `guide-07-update.md`, with `uv sync` as in
step 1 in place of `uv pip install`.

The service listens on this computer only. For an office network put a proxy with `https` in front of it.

## When something is wrong

| You see | Do this |
|---|---|
| "The deck maker does not answer now" | `docker compose -f compose.app.yml up -d deck`. Everything else goes on working |
| "This is not a name Netie answers to" | Add the name to `CREW_HOSTS` |
| The owner forgot the password | `docker compose -f compose.app.yml exec app python -m CortexOS.crew.signin owner-link --address <address people open>` |
| "Netie cannot write to its folder" | The folder must belong to user 1200 |
| "Too many tries" for everyone | Behind Docker Desktop all people seem to come from one place. Wait five minutes |
