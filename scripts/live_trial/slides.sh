#!/usr/bin/env bash
# On the NAS. The new Crew image with a copy of the deck maker, no network, a made-up DMS. Touches only team-crew-*.
#   slides.sh NEW_IMAGE DECK_IMAGE
set -euo pipefail
BASE=/mnt/cache/netie-apps/build/team-crew
NEW=$1 DECK=$2
clean() { docker rm -f team-crew-app team-crew-deck team-crew-core >/dev/null 2>&1 || true; }
clean
rm -rf "$BASE/slides-data" "$BASE/share"
mkdir -p "$BASE/slides-data" "$BASE/share" && chown 1200:1200 "$BASE/slides-data" "$BASE/share"
docker run -d --name team-crew-core --network none --no-healthcheck --user 0 -v "$BASE/code:/sim:ro" -v "$BASE/share:/share" -e PYTHONPATH=/sim --entrypoint python "$NEW" /sim/scripts/live_trial/relay.py in >/dev/null
docker run -d --name team-crew-deck --network container:team-crew-core "$DECK" >/dev/null
docker run -d --name team-crew-app --network container:team-crew-core --user 1200:1200 --memory 2g -v "$BASE/slides-data:/data" -v "$BASE/share:/share" -v "$BASE/code:/sim:ro" \
  -e CREW_DATA_DIR=/data -e CREW_AUDIENCE=customer -e CREW_ROUTINES=0 -e CREW_LIVE_PROBES=0 -e CREW_ALLOW_OLLAMA=0 -e CREW_DEMO_DIRECT=1 \
  -e CREW_PROVIDER=openai-compatible -e CREW_OPENAI_BASE_URL=http://127.0.0.1:9/v1 -e CREW_OPENAI_MODEL=none -e OPENAI_API_KEY=trial-needs-no-key \
  -e CREW_DECK_URL=http://127.0.0.1:8790 -e CREW_DMS_URL=http://127.0.0.1:18972 -e CREW_DMS_SPACE=7a3c3e2c-3a74-4c2f-9c57-0021b5dfc17a \
  "$NEW" python -m CortexOS.crew.server --host 127.0.0.1 --port 8021 >/dev/null
for _ in $(seq 1 100); do
  docker exec team-crew-app python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8021/', timeout=5); u.urlopen('http://127.0.0.1:8790/health', timeout=5)" >/dev/null 2>&1 && break
  sleep 3
done
docker exec team-crew-app python /sim/scripts/live_trial/slides.py || { docker logs team-crew-deck 2>&1 | tail -8 | cut -c1-200; }
clean
rm -rf "$BASE/slides-data"
echo SLIDES DONE
