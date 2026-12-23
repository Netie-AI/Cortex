#!/bin/sh
# Starts one or more computers for helpers on any Linux server with Docker: an Unraid NAS, Ubuntu, Debian, a rented one.
#
#   ./run.sh up        build the image if it is not there, start the computers, say what to write into Crew
#   ./run.sh prove     ask each computer from the inside for addresses it must not reach
#   ./run.sh state     what is running
#   ./run.sh update    build the image anew (repairs of the browser) and start the computers with it
#   ./run.sh down      stop them and keep their files
#   ./run.sh remove    stop them and erase their files
#
# Settings, before the command: COUNT=2 ./run.sh up
#   COUNT      how many computers                                (1)
#   NAME       the beginning of their names                      (netie-computer)
#   BIND       the address of this server they answer on         (127.0.0.1)
#              "house" is the one it has in your own network
#   PORT       the first port, one for each computer             (8700)
#   NET        a Docker network Crew is in. Then no port is opened at all, and Crew finds them by name.
#   PUBLIC=1   answer on all addresses, with TLS. For a rented server without a VPN.
#   ALSO_SHUT  more addresses the computers may never open, such as the public address of your office
#   MEMORY     for each browser                                  (1800m)
#   DIR        where the token and the certificate lie
#
# No firewall rule is written and none is needed. The box has no network (--network none). Its door is a second small
# container, and the two only share a folder with two sockets. That is the same on Unraid and on Ubuntu, and it does not
# go away when a firewall is reloaded.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
COUNT=${COUNT:-1} NAME=${NAME:-netie-computer} PORT=${PORT:-8700} BIND=${BIND:-127.0.0.1} NET=${NET:-} PUBLIC=${PUBLIC:-}
MEMORY=${MEMORY:-1800m} IMAGE=${IMAGE:-netie-computer} ALSO_SHUT=${ALSO_SHUT:-} BUILD_ARGS=${BUILD_ARGS:-}
if [ -z "${DIR:-}" ]; then
  if [ -d /mnt/user/appdata ]; then DIR=/mnt/user/appdata/netie-computer; else DIR=/opt/netie-computer; fi
fi

stop() { echo "$*" >&2; exit 1; }
each() { n=1; while [ "$n" -le "$COUNT" ]; do "$1" "$NAME-$n" $((PORT + n - 1)); n=$((n + 1)); done; }
there() { docker ps -a --format '{{.Names}}' | grep -E "^$NAME-[0-9]+(-door|-run)?\$" || true; }

command -v docker >/dev/null 2>&1 || stop "Docker is not here. On Ubuntu: curl -fsSL https://get.docker.com | sh"
docker info >/dev/null 2>&1 || stop "Docker does not answer. Is it running, and may you use it? Try with sudo."
case "$COUNT" in ''|*[!0-9]*|0) stop "COUNT is how many computers, such as 2.";; esac

build() {
  # shellcheck disable=SC2086
  docker build $1 $BUILD_ARGS -t "$IMAGE" "$HERE"
}

own_addresses() {
  # The server's own addresses on the internet: a page must not reach the server it is shown on.
  if command -v ip >/dev/null 2>&1; then
    ip -o addr show scope global 2>/dev/null | awk '{split($4, a, "/"); print a[1]}' | tr '\n' ','
  fi
}

secrets() {
  mkdir -p "$DIR" && chmod 700 "$DIR"
  if [ ! -s "$DIR/token" ]; then
    (umask 077; docker run --rm --network none "$IMAGE" python3 -c 'import secrets; print(secrets.token_hex(32))' > "$DIR/token")
  fi
  chown 10001:10001 "$DIR/token" 2>/dev/null || stop "The token in $DIR has to belong to the user of the box. Start this as root (sudo)."
  chmod 400 "$DIR/token"
  if [ -n "$PUBLIC" ] && [ ! -s "$DIR/cert.pem" ]; then
    (umask 077; printf '[req]\ndistinguished_name=d\n[d]\n' | docker run --rm -i --network none "$IMAGE" openssl req -config /dev/stdin -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 -subj /CN=netie-computer -keyout - -out - > "$DIR/both.pem") || { rm -f "$DIR/both.pem"; stop "The certificate could not be made."; }
    sed -n '/BEGIN PRIVATE KEY/,/END PRIVATE KEY/p' "$DIR/both.pem" > "$DIR/key.pem"
    sed -n '/BEGIN CERTIFICATE/,/END CERTIFICATE/p' "$DIR/both.pem" > "$DIR/cert.pem"
    rm -f "$DIR/both.pem"
    chown 10001:10001 "$DIR/key.pem" "$DIR/cert.pem" && chmod 400 "$DIR/key.pem" "$DIR/cert.pem"
  fi
}

mark() { docker run --rm --network none -v "$DIR/cert.pem:/c.pem:ro" "$IMAGE" sh -c "openssl x509 -in /c.pem -outform DER | sha256sum | cut -d' ' -f1"; }

clear_one() { docker rm -f "$1" "$1-run" "$1-door" >/dev/null 2>&1 || true; }

# What all three have: no rights, nothing to write on but what is named, an end to memory and processes.
walls="--restart unless-stopped --read-only --cap-drop ALL --security-opt no-new-privileges --log-opt max-size=5m --log-opt max-file=2 --init"

start_one() {
  one=$1 port=$2
  clear_one "$one"
  if [ -n "$NET" ]; then way="--network $NET"
  elif [ -n "$PUBLIC" ]; then way="--network $NAME -p $port:8700"
  else way="--network $NAME -p $BIND:$port:8700"; fi
  if [ -n "$PUBLIC" ]; then
    tls="-v $DIR/cert.pem:/run/cert.pem:ro -v $DIR/key.pem:/run/key.pem:ro -e CREW_BOX_CERT=/run/cert.pem -e CREW_BOX_CERT_KEY=/run/key.pem"
  else tls=""; fi
  # shellcheck disable=SC2086
  docker run -d --name "$one-door" $walls $way $tls --memory 192m --pids-limit 100 --tmpfs /tmp:size=8m \
    -e "CREW_BOX_ALSO_SHUT=$ALSO_SHUT,$(own_addresses)" -v "$one-wire:/wire" "$IMAGE" python3 /box/door.py >/dev/null
  # shellcheck disable=SC2086
  docker run -d --name "$one-run" $walls --network none --memory 1g --memory-swap 1g --cpus 1 --pids-limit 100 --tmpfs /tmp:size=256m \
    -v "$one-run:/run-wire" -v "$one-files:/files" "$IMAGE" python3 /box/runner.py >/dev/null
  # shellcheck disable=SC2086
  docker run -d --name "$one" $walls --network none --memory "$MEMORY" --memory-swap "$MEMORY" --pids-limit 700 --shm-size 512m --tmpfs /tmp:size=64m \
    --security-opt "seccomp=$HERE/seccomp.json" -e CREW_BOX_TOKEN_FILE=/run/token -v "$DIR/token:/run/token:ro" \
    -v "$one-wire:/wire" -v "$one-run:/run-wire" -v "$one-files:/files" -v "$one-home:/home/box" \
    --health-cmd "python3 /box/box.py --healthy" --health-interval 60s --health-start-period 60s --health-timeout 15s "$IMAGE" >/dev/null
}

wait_one() {
  tries=0
  while ! docker exec "$1" python3 /box/box.py --healthy >/dev/null 2>&1; do
    tries=$((tries + 1))
    if [ "$tries" -gt 60 ]; then docker logs --tail 20 "$1" >&2; stop "$1 did not start. Its last words stand above."; fi
    sleep 2
  done
  tries=0
  until docker logs "$1" 2>&1 | grep -q 'the gate: '; do tries=$((tries + 1)); [ "$tries" -gt 90 ] && break; sleep 2; done
  docker logs "$1" 2>&1 | grep 'the gate: ' | tail -1 | sed "s/^.*the gate: /$1: the gate is /"
}

lines() {
  out="" n=1
  if [ -n "$PUBLIC" ]; then
    print=$(mark)
    host=${ADDRESS:-$(ip -4 -o addr show scope global 2>/dev/null | awk '{split($4, a, "/"); print a[1]; exit}')}
  fi
  while [ "$n" -le "$COUNT" ]; do
    p=$((PORT + n - 1))
    if [ -n "$NET" ]; then at="http://$NAME-$n-door:8700"
    elif [ -n "$PUBLIC" ]; then at="https://$host:$p#$print"
    else at="http://$BIND:$p"; fi
    out="$out${out:+;}Computer $n=$at"
    n=$((n + 1))
  done
  echo
  echo "Give these two to Crew:"
  echo "  CREW_COMPUTERS=\"$out\""
  echo "  CREW_COMPUTERS_TOKEN_FILE=   a file with what stands in $DIR/token"
}

up() {
  if [ "$BIND" = house ]; then
    BIND=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") {print $(i + 1); exit}}')
    [ -n "$BIND" ] || stop "The address of this server could not be found. Write it: BIND=192.168.1.10"
  fi
  if [ -z "$PUBLIC" ] && [ -z "$NET" ]; then
    case "$BIND" in
      127.*|10.*|192.168.*|100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*|172.1[6-9].*|172.2[0-9].*|172.3[01].*) ;;
      *) stop "BIND=$BIND is open to everybody, and without TLS the token could be read on the way. Use PUBLIC=1, or an address of your own network or VPN.";;
    esac
  fi
  docker image inspect "$IMAGE" >/dev/null 2>&1 || build ""
  if [ -n "$NET" ]; then docker network inspect "$NET" >/dev/null 2>&1 || stop "There is no Docker network called $NET."
  else docker network inspect "$NAME" >/dev/null 2>&1 || docker network create "$NAME" >/dev/null; fi
  secrets
  each start_one
  echo "Started. Each computer now checks that nothing can be sent without a yes. That takes up to a minute."
  each wait_one
  lines
}

prove_one() { echo "$1"; docker exec "$1" python3 /box/prove.py || bad=1; }
volumes() { docker volume ls -q | grep -E "^$NAME-[0-9]+-(wire|run|files|home)\$" || true; }

case "${1:-}" in
  up) up;;
  update) build "--pull --no-cache"; up;;
  prove) bad=0; each prove_one; exit "$bad";;
  state) docker ps -a --filter "name=^$NAME-" --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}';;
  down) for c in $(there); do docker rm -f "$c" >/dev/null; done; echo "Stopped. The files are kept.";;
  remove) for c in $(there); do docker rm -f "$c" >/dev/null; done; for v in $(volumes); do docker volume rm "$v" >/dev/null; done; echo "Stopped and erased. The token stays in $DIR.";;
  *) sed -n '2,28p' "$0" | sed 's/^# \{0,1\}//'; exit 1;;
esac
