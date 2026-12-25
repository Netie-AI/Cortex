#!/usr/bin/env bash
# On the NAS. Rehearses crew_live_switch.sh on a copy of the live data, behind a Caddy door like the real one.
# Touches only team-crew-* containers and the network team-crew-net, which has no way out.
#   switch_rehearsal.sh NEW_IMAGE OLD_IMAGE
set -euo pipefail
BASE=/mnt/cache/netie-apps/build/team-crew
NEW=$1 OLD=$2
LIVE=/mnt/cache/netie-apps/svc/crew
NAME=netie.tailc6ff2e.ts.net

clean() {
  docker rm -f team-crew-app team-crew-app-before team-crew-core team-crew-door team-crew-tls team-crew-driver >/dev/null 2>&1 || true
  docker network rm team-crew-net >/dev/null 2>&1 || true
}
clean
rm -rf "$BASE/livecopy" "$BASE/backups"
cp -a "$LIVE" "$BASE/livecopy"
docker network create --internal team-crew-net >/dev/null
docker run -d --name team-crew-core --network team-crew-net --no-healthcheck --entrypoint sleep "$NEW" infinity >/dev/null
docker run -d --name team-crew-door --network team-crew-net caddy:2 caddy reverse-proxy --from :8098 --to team-crew-core:8021 >/dev/null
printf '{\n auto_https disable_redirects\n}\nhttps://%s:8806 {\n tls internal\n reverse_proxy team-crew-door:8098\n}\n' "$NAME" >"$BASE/Caddyfile"
docker run -d --name team-crew-tls --network team-crew-net -v "$BASE/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2 >/dev/null

# The app as live runs it: same limits, same command, same health question, sign-in not set.
docker run -d --name team-crew-app --network container:team-crew-core --user 1200:1200 --restart unless-stopped \
  --cap-drop ALL --security-opt no-new-privileges --cpus 2 --memory 2g --memory-swap 4g -v "$BASE/livecopy:/data" \
  -e CREW_DATA_DIR=/data -e CREW_AUDIENCE=customer -e CREW_ROUTINES=0 -e CREW_LIVE_PROBES=0 -e CREW_ALLOW_OLLAMA=0 -e CREW_MANY_COMPANIES=1 \
  -e CREW_DEMO_DIRECT=1 -e CREW_PROVIDER=openai-compatible -e CREW_OPENAI_BASE_URL=http://127.0.0.1:9/v1 -e CREW_OPENAI_MODEL=none -e OPENAI_API_KEY=trial-needs-no-key \
  --health-cmd "python -c \"import urllib.request as u; u.urlopen('http://127.0.0.1:8021/crew/bots/status', timeout=8)\"" \
  --health-interval 20s --health-timeout 10s --health-start-period 240s "$OLD" python -m CortexOS.crew.server --host 0.0.0.0 --port 8021 >/dev/null

ip() { docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$1"; }
healthy() { for _ in $(seq 1 120); do [ "$(docker inspect -f '{{.State.Health.Status}}' team-crew-app)" = healthy ] && return 0; sleep 3; done; return 1; }
healthy || { echo "the old app did not come up"; exit 1; }
chats() { curl -s -m 30 "http://$(ip team-crew-door):8098/crew/spaces" | jq length; }
echo "old app, chats: $(chats)"

switch() {
  CONTAINER=team-crew-app DOOR=team-crew-door DATA="$BASE/livecopy" BACKUP_ROOT="$BASE/backups" \
    URLS="http://$(ip team-crew-door):8098 http://192.168.137.65:8806 https://$NAME:8806" \
    CURL_EXTRA="--resolve $NAME:8806:$(ip team-crew-tls) --connect-to 192.168.137.65:8806:$(ip team-crew-door):8098" \
    bash "$BASE/code/scripts/ops/crew_live_switch.sh" "$@"
}
echo "== a switch whose check fails"
FAIL_CHECK=1 switch "$NEW" || echo "exit $?"
echo "after the automatic rollback: image $(docker inspect -f '{{.Config.Image}}' team-crew-app), chats: $(chats)"
echo "== the switch"
sleep 2
switch "$NEW"
echo "== the owner, through the door"
docker run --rm --name team-crew-driver --network team-crew-net --user 0 -v "$BASE/code:/sim:ro" -v "$BASE/livecopy:/data:ro" team-crew-pw:1 python -u /sim/scripts/live_trial/door.py
echo "== back again"
switch --rollback "$(ls -d "$BASE"/backups/crew-switch-* | tail -1)"
echo "after --rollback: image $(docker inspect -f '{{.Config.Image}}' team-crew-app), chats: $(chats)"
docker exec team-crew-app python -c '
import sqlite3; db = sqlite3.connect("/data/crew.db")
print("private chats under the old name:", db.execute("select count(*) from bot_profiles where room = ?", ("person",)).fetchone()[0])'
clean
rm -rf "$BASE/livecopy" "$BASE/backups" "$BASE/Caddyfile"
echo REHEARSAL DONE
