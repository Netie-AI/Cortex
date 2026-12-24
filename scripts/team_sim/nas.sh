#!/bin/sh
# Run on the NAS. Touches only containers named team-crew-*, and starts the exam lane netie-dms-shim-bench2.
# sh nas.sh up|run|ops|down   (code in $BASE/code)
set -eu
BASE=/mnt/cache/netie-apps/build/team-crew
IMG=netie-crew:a419d6d
NET="--network container:netie-core --cpuset-cpus 4-11 --cpu-shares 256"
RUN="docker run -d $NET -v $BASE/code:/sim:ro -v $BASE/data:/data -v $BASE/share:/share -w /sim -e PYTHONPATH=/sim -e PYTHONDONTWRITEBYTECODE=1 --entrypoint python"

case "$1" in
up)
  docker rm -f team-crew-app team-crew-support team-crew-driver >/dev/null 2>&1 || true
  rm -rf "$BASE/data" "$BASE/share"
  mkdir -p "$BASE/data" "$BASE/share"
  chown 1000:1000 "$BASE/data" "$BASE/share" 2>/dev/null || true
  docker start netie-dms-shim-bench2 >/dev/null
  $RUN --name team-crew-support --user 0 -e SIM_SEND_TOOL="${SIM_SEND_TOOL:-}" -e SIM_SCRIPT="${SIM_SCRIPT:-}" $IMG scripts/team_sim/support.py >/dev/null
  i=0; while [ ! -f "$BASE/share/support.json" ] && [ $i -lt 60 ]; do sleep 1; i=$((i+1)); done
  $RUN --name team-crew-app --user 0 \
    -e CREW_SIGNIN=1 -e CREW_AUDIENCE=customer -e CREW_DATA_DIR=/data -e CREW_DEMO_DIRECT=1 \
    -e CREW_PROVIDER=openai-compatible -e CREW_OPENAI_BASE_URL=http://127.0.0.1:18971/v1 -e CREW_OPENAI_MODEL=claude \
    -e OPENAI_API_KEY=team-sim-needs-no-key -e CREW_DMS_URL=http://127.0.0.1:18972 -e CREW_DMS_SPACE=harimau \
    -e CREW_MAIL_TEST_HOSTS=1 -e CREW_MAIL_CA=/share/ca.pem -e CREW_OPENVAULT=1 -e CREW_OPENVAULT_URL=http://127.0.0.1:18973 \
    -e CORTEX_COMPUTER_CONTROL="${SIM_SEND_TOOL:-}" -e CREW_ROUTINES=1 -e CREW_LIVE_PROBES=0 -e CREW_ALLOW_OLLAMA=0 \
    $IMG -m CortexOS.crew.server --host 127.0.0.1 --port 18970 >/dev/null
  ;;
run)
  docker rm -f team-crew-driver >/dev/null 2>&1 || true
  $RUN --name team-crew-driver --user 0 -e SIM_SOAK_S="${2:-3600}" $IMG "scripts/team_sim/${3:-team}.py" >/dev/null
  ;;
ops)  # the only docker work the driver can ask for, on team-crew-app alone; also a line of numbers a minute
  n=0
  while docker ps -q -f name=team-crew-driver | grep -q .; do
    if [ -f "$BASE/share/op" ]; then
      op=$(cat "$BASE/share/op"); rm -f "$BASE/share/op"
      t0=$(date +%s)
      case "$op" in
        restart) docker restart team-crew-app >/dev/null ;;
        kill) docker kill -s KILL team-crew-app >/dev/null; sleep 3; docker start team-crew-app >/dev/null ;;
      esac
      echo "$(date +%H:%M:%S) docker $op took $(( $(date +%s) - t0 ))s" >> "$BASE/share/soak.log"
      touch "$BASE/share/op.done"
    fi
    n=$((n+1))
    if [ $((n % 60)) -eq 1 ]; then
      fd=$(docker exec team-crew-app sh -c 'ls /proc/1/fd | wc -l; grep -E "VmRSS|Threads" /proc/1/status' 2>/dev/null | awk '{printf "%s ", $(NF==1?1:2)}')
      echo "$(date +%H:%M) fd_rss_threads=$fd data_kb=$(du -sk $BASE/data | cut -f1) db_kb=$(du -skc $(find $BASE/data -name '*.db*') | tail -1 | cut -f1) restarts=$(docker ps -f name=team-crew-app --format '{{.Status}}' | tr ' ' '_')" >> "$BASE/share/soak.log"
    fi
    sleep 1
  done
  ;;
down)
  docker rm -f team-crew-app team-crew-support team-crew-driver >/dev/null 2>&1 || true
  ;;
esac
