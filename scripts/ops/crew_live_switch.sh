#!/usr/bin/env bash
# Switch the NAS Crew app to a new image: back up, switch, check, roll back by itself.
#   crew_live_switch.sh NEW_IMAGE           switch
#   crew_live_switch.sh --rollback DIR      go back using the backup in DIR
# Only the app container changes. The door, the shim, the computers and netie-core stay.
# The old container is kept, stopped, as <name>-before. Never prints a setting's value or the setup code.
# Every name below can be overridden for a rehearsal.
set -euo pipefail

CONTAINER=${CONTAINER:-netie-crew-app}
DOOR=${DOOR:-netie-crew-door}
DATA=${DATA:-/mnt/cache/netie-apps/svc/crew}
BACKUP_ROOT=${BACKUP_ROOT:-/mnt/cache/netie-apps/backups}
# The ways the live app is reached: the door itself, the LAN address, the Tailscale name.
URLS=${URLS:-"http://127.0.0.1:8098 http://192.168.137.65:8806 https://netie.tailc6ff2e.ts.net:8806"}
CURL_EXTRA=${CURL_EXTRA:---resolve netie.tailc6ff2e.ts.net:8806:100.95.23.108}
FAIL_CHECK=${FAIL_CHECK:-0} # 1 = pretend a check failed, to rehearse the rollback

say() { printf '%s %s\n' "$(date +%H:%M:%S)" "$*"; }
die() { say "STOP: $*"; exit 1; }
of() { docker inspect -f "$2" "$1"; }
web() { curl -sk $CURL_EXTRA -m 30 "$@"; } # CURL_EXTRA is several words

tool() { # tool IMAGE PYTHON : on the data folder, with no network
  docker run --rm --network none --user "$(cat "$B/user")" -v "$DATA:/data" --entrypoint python "$1" -c "$2"
}
# One line per table that holds what people made: rows never go down in a switch.
COUNT='
import sqlite3
db = sqlite3.connect("/data/crew.db")
for t in ("spaces", "messages", "agents", "confirms"):
    print(t, db.execute("select count(*) from " + t).fetchone()[0])'
SOUND='
import glob, sqlite3, sys
bad = [p for p in glob.glob("/data/**/*.db", recursive=True) if sqlite3.connect(p).execute("pragma quick_check").fetchone()[0] != "ok"]
print("databases", len(glob.glob("/data/**/*.db", recursive=True)), "bad", len(bad))
sys.exit(1 if bad else 0)'

wait_healthy() { # wait_healthy NAME : up to 6 minutes, the model library loads before the port opens
  for _ in $(seq 1 120); do
    [ "$(of "$1" '{{.State.Health.Status}}' 2>/dev/null)" = healthy ] && return 0
    [ "$(of "$1" '{{.RestartCount}}' 2>/dev/null || echo 0)" -gt 2 ] && return 1
    sleep 3
  done
  return 1
}

checks() { # checks DIR
  wait_healthy "$CONTAINER" || { say "CHECK FAILED: the app is not healthy"; return 1; }
  say "check ok: healthy"
  local url code said
  for url in $URLS; do
    code=$(web -o /dev/null -w '%{http_code}' "$url/signin" || true)
    [ "$code" = 200 ] || { say "CHECK FAILED: $url/signin answered $code"; return 1; }
    web "$url/crew/signin/me" | grep -q '"needs_setup"' || { say "CHECK FAILED: $url does not say who is signed in"; return 1; }
    # A wrong password on purpose: the refusal must be about the password, not about where the page came from.
    said=$(web -H "Origin: $url" -H "Content-Type: application/json" -d '{"email":"nobody@example.invalid","password":"not the password"}' "$url/crew/signin/enter" || true)
    case "$said" in
      *"Another website"* | "") say "CHECK FAILED: sign-in does not work from $url"; return 1 ;;
    esac
    [ "$(web -o /dev/null -w '%{http_code}' "$url/crew/spaces")" = 401 ] || { say "CHECK FAILED: $url shows chats without sign-in"; return 1; }
    say "check ok: $url"
  done
  local now
  now=$(docker exec "$CONTAINER" python -c "$COUNT") || { say "CHECK FAILED: the chats cannot be read"; return 1; }
  awk 'NR==FNR{old[$1]=$2;next} $2+0 < old[$1]+0 {bad=1} END{exit bad}' "$1/counts" <(printf '%s\n' "$now") \
    || { say "CHECK FAILED: rows are missing"; return 1; }
  say "check ok: chats and messages all there"
  docker exec "$CONTAINER" python -c "$SOUND" || { say "CHECK FAILED: a database is damaged"; return 1; }
}

rollback() { # rollback DIR
  B=$1
  local new
  new=$(cat "$B/new_image")
  if ! docker inspect "$CONTAINER-before" >/dev/null 2>&1; then
    # Nothing was renamed yet: the old container is still the one with the name.
    docker start "$CONTAINER" >/dev/null && say "ROLLBACK done: the old app was not replaced" && return 0
  fi
  say "ROLLBACK: removing the new app"
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  # Chats the owner took over go back to where the old release looks for them.
  tool "$new" 'import sys; sys.path.insert(0, "/app"); from CortexOS.crew import before_signin as b; print("put back", b.unclaim("/data"), "values")' \
    || say "ROLLBACK: could not put the claimed chats back; the old app still starts"
  docker rename "$CONTAINER-before" "$CONTAINER"
  docker start "$CONTAINER" >/dev/null
  if wait_healthy "$CONTAINER"; then
    say "ROLLBACK done: the old app is serving. Backup kept in $B"
  else
    say "ROLLBACK NEEDS A PERSON. Backup in $B (data.tar)"
    return 1
  fi
}

if [ "${1:-}" = "--rollback" ]; then
  rollback "${2:?backup folder}"
  exit
fi

NEW=${1:?usage: crew_live_switch.sh NEW_IMAGE}
say "preflight"
command -v jq >/dev/null || die "jq is needed"
docker image inspect "$NEW" >/dev/null 2>&1 || die "image $NEW is not on this machine"
OLD=$(of "$CONTAINER" '{{.Config.Image}}')
[ "$OLD" != "$NEW" ] || die "already on $NEW"
docker inspect "$CONTAINER-before" >/dev/null 2>&1 && die "$CONTAINER-before exists from an earlier switch; remove it first"
[ "$(of "$CONTAINER" '{{.State.Health.Status}}')" = healthy ] || die "the app is not healthy now; fix that first"
[ "$(of "$CONTAINER" "{{range .Mounts}}{{if eq .Destination \"/data\"}}{{.Source}}{{end}}{{end}}")" = "$DATA" ] || die "the app does not use $DATA"

B="$BACKUP_ROOT/crew-switch-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$B" && chmod 700 "$B"
echo "$NEW" >"$B/new_image"
docker inspect "$CONTAINER" >"$B/old.json"
chmod 600 "$B/old.json"
jq -r '.[0].Config.User' "$B/old.json" >"$B/user"
jq -r '.[0].Config.Env[]' "$B/old.json" | grep -vE '^(CREW_SIGNIN|CREW_TRUSTED_PROXY)=' >"$B/env"
chmod 600 "$B/env"
echo "CREW_SIGNIN=1" >>"$B/env"
DOOR_IP=$(of "$DOOR" '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' | awk '{print $1}')
[ -n "$DOOR_IP" ] || die "the door $DOOR has no address"
echo "CREW_TRUSTED_PROXY=$DOOR_IP" >>"$B/env"

# The same limits, mounts and command as the running container.
args=()
while IFS= read -r line; do args+=("$line"); done < <(jq -r '.[0] | .HostConfig as $h |
  ["--network", $h.NetworkMode, "--user", .Config.User, "--restart", $h.RestartPolicy.Name],
  [$h.CapDrop // [] | .[] | "--cap-drop", .], [$h.CapAdd // [] | .[] | "--cap-add", .],
  [$h.SecurityOpt // [] | .[] | "--security-opt", .], [$h.Binds // [] | .[] | "-v", .],
  (if $h.NanoCpus > 0 then ["--cpus", ($h.NanoCpus / 1000000000 | tostring)] else [] end),
  (if $h.Memory > 0 then ["--memory", ($h.Memory | tostring), "--memory-swap", ($h.MemorySwap | tostring)] else [] end)
  | .[]' "$B/old.json")
cmd=()
while IFS= read -r line; do cmd+=("$line"); done < <(jq -r '.[0].Config.Cmd[]' "$B/old.json")
jq 'del(.[0].Config.Env)' "$B/old.json" >"$B/old.tmp" && mv "$B/old.tmp" "$B/old.json"
chmod 600 "$B/old.json"

STOPPED=0
on_exit() {
  local rc=$?
  trap - EXIT
  if [ "$rc" -ne 0 ] && [ "$STOPPED" = 1 ]; then
    say "something failed (exit $rc): rolling back"
    rollback "$B" || true
  fi
  exit "$rc"
}
trap on_exit EXIT
trap 'exit 1' INT TERM HUP

say "stopping the app, then backup (writes stop here)"
STOPPED=1
T0=$(date +%s)
docker stop "$CONTAINER" >/dev/null
tar -C "$DATA" -cf "$B/data.tar" .
tar -tf "$B/data.tar" >/dev/null || die "the backup does not read back"
tool "$OLD" "$COUNT" >"$B/counts"
chmod 600 "$B/data.tar"
say "backup in $B ($(du -sh --apparent-size "$B" | cut -f1))"

say "switching $OLD -> $NEW"
docker rename "$CONTAINER" "$CONTAINER-before"
# The old health check asks a page that now wants a sign-in, so this one asks /healthz.
docker run -d --name "$CONTAINER" "${args[@]}" --env-file "$B/env" \
  --health-cmd "python -c \"import urllib.request as u; u.urlopen('http://127.0.0.1:8021/healthz', timeout=8)\"" \
  --health-interval 20s --health-timeout 10s --health-start-period 240s --health-retries 3 \
  "$NEW" "${cmd[@]}" >/dev/null
rm -f "$B/env"
checks "$B" || exit 1
say "the app was down about $(($(date +%s) - T0)) s"
[ "$FAIL_CHECK" = 0 ] || die "rehearsal: a failed check"
STOPPED=0
say "SWITCHED to $NEW. To go back: $0 --rollback $B"
if [ -f "$DATA/signin-setup-code.txt" ]; then
  say "Nobody owns this Crew yet. Open /signin. The setup code is in the file $DATA/signin-setup-code.txt"
  say "After the first sign-in, press 'Make them mine' to get the chats written before."
fi
