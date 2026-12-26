#!/bin/sh
# On the NAS. Touches only team-crew-* containers and the lane netie-dms-shim-bench2. The live data is only read.
# Trial of one thing: what the server is doing while it does not answer. sh diag.sh <new-image> <old-image> <space-id>
set -eu
BASE=/mnt/cache/netie-apps/build/team-crew
NEW=$1 OLD=$2 SPACE=$3
PW=mcr.microsoft.com/playwright/python:v1.55.0-noble
LIVE=/mnt/cache/netie-apps/svc/crew

clean() { docker rm -f team-crew-live team-crew-relay team-crew-support team-crew-driver >/dev/null 2>&1 || true; }
clean
rm -rf "$BASE/livecopy" "$BASE/share"
mkdir -p "$BASE/share" && chown 1200:1200 "$BASE/share"
cp -a "$LIVE" "$BASE/livecopy"
docker start netie-dms-shim-bench2 >/dev/null
docker run -d --name team-crew-relay --network container:netie-core --user 0 -v $BASE/code:/sim:ro -v $BASE/share:/share --entrypoint python $NEW /sim/scripts/live_trial/relay.py out >/dev/null

# support holds the network (which is none), so it outlives the kill of the app.
docker run -d --name team-crew-support --network none --user 0 -v $BASE/code:/sim:ro -v $BASE/share:/share -e PYTHONPATH=/sim --entrypoint python $NEW /sim/scripts/live_trial/relay.py in >/dev/null

app() { # image signin
  docker rm -f team-crew-live >/dev/null 2>&1 || true
  docker run -d --name team-crew-live --network container:team-crew-support --user 1200:1200 --memory 2g -v $BASE/livecopy:/data -v $BASE/share:/share -v $BASE/code:/sim:ro \
    -e CREW_SIGNIN=$2 -e CREW_AUDIENCE=customer -e CREW_DATA_DIR=/data -e CREW_DEMO_DIRECT=1 -e CREW_PROVIDER=openai-compatible \
    -e CREW_OPENAI_BASE_URL=http://127.0.0.1:8120/v1 -e CREW_OPENAI_MODEL=claude -e OPENAI_API_KEY=trial-needs-no-key \
    -e CREW_DMS_URL=http://127.0.0.1:18972 -e CREW_DMS_SPACE=$SPACE -e CREW_MANY_COMPANIES=1 -e CREW_ROUTINES=0 -e CREW_LIVE_PROBES=0 \
    -e CREW_ALLOW_OLLAMA=0 -e CORTEX_COMPUTER_CONTROL=1 -e PYTHONASYNCIODEBUG=1 $1 python -m CortexOS.crew.server --host 127.0.0.1 --port 8021 >/dev/null
}
browse() { # mode
  rm -f "$BASE/share/op" "$BASE/share/op.done"
  docker rm -f team-crew-driver >/dev/null 2>&1 || true
  docker run -d --name team-crew-driver --network container:team-crew-support --user 0 -v $BASE/code:/sim:ro -v $BASE/share:/share -v $BASE/livecopy:/data:ro $PW python -u /sim/scripts/live_trial/browse.py $1 >/dev/null
  while docker ps -q -f name=team-crew-driver | grep -q .; do
    if [ -f "$BASE/share/op" ]; then
      rm -f "$BASE/share/op"
      docker kill -s KILL team-crew-live >/dev/null; sleep 2; docker start team-crew-live >/dev/null
      touch "$BASE/share/op.done"
    fi
    if [ ! -f "$BASE/diag.txt" ] && docker logs team-crew-driver 2>&1 | grep -q "NO ANSWER"; then
      P=$(docker inspect -f '{{.State.Pid}}' team-crew-live)
      docker exec team-crew-support python -c 'import urllib.request as u,time
for p in ["/","/crew/signin/me"]:
  t=time.time()
  try: c=u.urlopen("http://127.0.0.1:8021"+p,timeout=8).status
  except Exception as e: c=str(e)[:40]
  print("PROBE",p,c,round(time.time()-t,1))' > $BASE/diag.txt 2>&1 || true
      docker run --rm --name team-crew-spy --pid=host --network none --cap-add SYS_PTRACE --entrypoint py-spy team-crew-spy:1 dump --native --pid $P >> $BASE/diag.txt 2>&1 || true
    fi
    sleep 2
  done
  docker logs team-crew-driver 2>&1 | cut -c1-600
  docker rm -f team-crew-driver >/dev/null 2>&1 || true
}

# the fake send tool, on the copy only
python_edit='import json,pathlib; p=pathlib.Path("/data/mcp_servers.json"); s=json.loads(p.read_text()) if p.exists() else []; s=[x for x in s if x["name"]!="post"]; s.append({"name":"post","command":["python","/sim/scripts/team_sim/post_mcp.py"],"armed":True,"screen":False}); p.write_text(json.dumps(s))'

rm -f "$BASE/diag.txt"
docker run --rm --name team-crew-driver --network none --user 1200:1200 -v $BASE/livecopy:/data --entrypoint python $NEW -c "$python_edit"
echo "== new image, sign-in on"; app $NEW 1; browse new
docker logs team-crew-live 2>&1 | grep -vE "HTTP/1.1" | grep -E "WARNING|ERROR|took " | grep -viE "token|secret" | cut -c1-200 | tail -12
clean; docker stop netie-dms-shim-bench2 >/dev/null; rm -rf "$BASE/livecopy"; echo DIAG DONE
