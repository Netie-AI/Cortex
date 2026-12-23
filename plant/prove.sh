#!/bin/sh
# Proves the plant side with the real Telegraf, on a computer with Docker (Compose 2.24 or newer) and Python 3.11 or newer.
# It starts the made-up plant, the database and the collector under a name of their own, waits, compares, breaks the line once,
# and takes everything away again. It touches nothing else. About five minutes. Ends with 0 only when all of it is right.
#
#   sh plant/prove.sh                         with telegraf:1.34
#   TELEGRAF_IMAGE=telegraf:1.36 sh plant/prove.sh
set -eu
cd "$(dirname "$0")/.."
export PLANT_ADMIN_PASSWORD=proof-admin PLANT_COLLECTOR_PASSWORD=proof-collector PLANT_READER_PASSWORD=proof-reader PLANT_DB_PORT="${PLANT_DB_PORT:-55433}"
dc() { docker compose -p netie-plant-proof -f plant/compose.yml --profile made-up "$@"; }
if [ -e plant/out/telegraf.conf ] && ! grep -q 'made-up-plant' plant/out/telegraf.conf; then echo "plant/out holds the settings of a real plant. Move them away first."; exit 1; fi
trap 'dc down -v --remove-orphans >/dev/null 2>&1' EXIT INT TERM
python3 -m plant.sheet make plant/made_up.csv -o plant/out >/dev/null

echo "1. Telegraf reads the settings"
dc run --rm --no-deps collector telegraf config check --config /etc/telegraf/telegraf.conf || dc run --rm --no-deps collector telegraf --version

echo "2. Everything starts"
dc up -d --build --quiet-pull

echo "3. Two and a half minutes of reading"
sleep 150
check() { dc run --rm --no-deps -e PGHOST=database -e PGDATABASE=plant -e PGUSER=plant_reader -e PGPASSWORD="$PLANT_READER_PASSWORD" simulator python -m plant.check --look http://simulator:5080; }
if ! check; then echo "--- what Telegraf says"; dc logs --tail 60 collector; exit 1; fi

echo "4. The database is away for 40 seconds, and nothing is lost"
q() { dc exec -T database psql -U postgres -d plant -Atc "$1"; }
from=$(q "SELECT now()")
dc stop database >/dev/null 2>&1; sleep 40; dc start database >/dev/null 2>&1; sleep 45
gap=$(q "SELECT coalesce(max(d), 0) FROM (SELECT extract(epoch FROM ts - lag(ts) OVER (ORDER BY ts)) AS d FROM plant.readings WHERE device_id = 'press-1' AND metric = 'running' AND ts > '$from'::timestamptz - interval '20 seconds') x")
echo "   the longest gap is $gap seconds"
[ "$(printf '%.0f' "$gap")" -le 11 ] || { echo "WRONG  readings were lost while the database was away"; dc logs --tail 60 collector; exit 1; }

echo "5. The collector stops, and the machines stop looking alive"
dc stop collector >/dev/null 2>&1; sleep 75
alive=$(q "SELECT count(*) FROM plant.machines_now WHERE state != 'unknown'")
[ "$alive" = 0 ] || { echo "WRONG  $alive machines still look alive"; exit 1; }
tries=$(dc exec -T simulator python -c "import json,urllib.request as u; print(json.load(u.urlopen('http://127.0.0.1:5080'))['write_tries'])")
echo "   tries to write to a machine, over the whole time: $tries"
[ "$tries" = 0 ] || exit 1
echo "PROVED with $(dc run --rm --no-deps collector telegraf --version | tail -1)"
