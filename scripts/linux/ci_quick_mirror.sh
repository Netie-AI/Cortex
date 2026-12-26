#!/usr/bin/env bash
# For CI: take Ubuntu's packages from the mirror that is quick right now.
#
# On 2026-12-27 two machines of thirteen got them from the usual one at 146 kB/s. One waited nine minutes for a font, the other
# ran out of its 40 minutes, and the run was red with nothing wrong in it. The day before it was the same.
#
# It asks the usual mirror for a list that every mirror has. Only when that is slow, and another is more than twice as quick, the
# other one goes first in apt's own list of mirrors. It never fails the job: at worst apt fetches from where it did before.
set -uo pipefail

LIST="${APT_MIRRORS:-/etc/apt/apt-mirrors.txt}"
USUAL=azure.archive.ubuntu.com
OTHER=archive.ubuntu.com
QUICK=2000000 # bytes in a second

if [ ! -f "$LIST" ]; then
  echo "No list of mirrors on this machine, so there is nothing to choose."
  exit 0
fi

speed() { # bytes in a second, measured for at most five seconds. 0 when it does not answer
  local got
  got=$(curl -s -o /dev/null -m 5 -w '%{http_code} %{speed_download}' "http://$1/ubuntu/dists/${CODENAME}/universe/binary-amd64/Packages.gz")
  case "$got" in
    200\ *) got=${got#200 } && echo "${got%%.*}" ;;
    *) echo 0 ;;
  esac
}

CODENAME=$(. /etc/os-release && echo "${VERSION_CODENAME:-noble}")
usual=$(speed "$USUAL")
echo "$USUAL: $((usual / 1000)) kB/s"
if [ "$usual" -ge "$QUICK" ]; then
  exit 0
fi
other=$(speed "$OTHER")
echo "$OTHER: $((other / 1000)) kB/s"
if [ "$other" -gt $((usual * 2)) ]; then
  printf 'http://%s/ubuntu/\tpriority:1\nhttp://%s/ubuntu/\tpriority:2\nhttp://security.ubuntu.com/ubuntu/\tpriority:3\n' "$OTHER" "$USUAL" |
    ${SUDO-sudo} tee "$LIST" > /dev/null
  echo "::notice::Ubuntu's packages come from $OTHER here: $((other / 1000)) kB/s instead of $((usual / 1000))."
fi
exit 0
