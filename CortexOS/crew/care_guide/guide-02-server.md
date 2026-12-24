# Install on a server or NAS

You need a Linux machine or VM with `git`, `uv` and Python 3.12, and read access to the code. Use one folder for the
program and another one for the data.

1. Get the program. The folder must not be under `/home`, because the service cannot see that.

       git clone --depth 1 -b main https://github.com/Netie-AI/Cortex /opt/cortex
       cd /opt/cortex
       uv venv --python 3.12 .venv
       uv pip install -p .venv/bin/python -e .

2. Try it by hand first, with a data folder that you can throw away.

       CREW_AUDIENCE=customer CREW_DATA_DIR=/tmp/netie-try .venv/bin/python -m CortexOS.crew --host 127.0.0.1 --port 8021

   In a second window:

       curl -fsS http://127.0.0.1:8021/crew/bots/status

   An answer in braces means that it runs. Stop it with Ctrl C.

3. Make it a service. `scripts/linux/cortex-crew.service` is ready for that. It runs as its own user, may write only to
   `/var/lib/cortex-crew`, and has limits on memory and processor. Read the notes at the top of the file.

       useradd --system --shell /usr/sbin/nologin cortex-crew
       install -d -m 700 /etc/cortex-crew
       install -m 600 /dev/null /etc/cortex-crew/crew.env
       install -m 644 scripts/linux/cortex-crew.service /etc/systemd/system/

   Put at least this into `/etc/cortex-crew/crew.env`. The topic data has the other names.

       CREW_AUDIENCE=customer
       CREW_ROUTINES=1

   Then start it. The service uses port 8020.

       systemctl daemon-reload
       systemctl enable --now cortex-crew
       curl -fsS http://127.0.0.1:8020/crew/bots/status

4. Do not open the port to the network. People reach it over Tailscale or another private network, with a proxy in front that
   speaks https, and only with sign-in on (`CREW_SIGNIN=1`, when this version has it). Care says whether sign-in is on.

5. Netie answers only to names it knows, so that another website cannot use somebody's browser to read it. This computer, private
   and Tailscale addresses, names under `ts.net` and names without a dot always work, also through a proxy that passes on the
   name the person typed (Caddy does that by itself). Any other name goes into the settings, with commas:

       CREW_HOSTS=netie.example.com, *.corp.example

   A name that is not on the list gets the answer 421. The log then says which name it was.

With Docker or on a NAS: `docs/INSTALL_ONE_APP.md` in the code. `Dockerfile.app` and `compose.app.yml` make one app of Crew and the
slide maker, with sign-in on, port 8020 on this computer only, and everything of the company in one volume. The same page has the
backup, the update and the way back for it, and the steps without Docker.

The image `ghcr.io/netie-ai/cortex`, which CI builds, starts Cortex on port 8010 and not Crew.
