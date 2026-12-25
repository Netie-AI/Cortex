# A computer for a helper: a small screen, Chromium, Python and a folder. One image, started three times by run.sh:
# the box (no network), its door (the only way out and in) and the part that runs programs (no network either).
# Everything in it comes from Debian. Build it again once a month: that is how the browser gets its repairs.
FROM debian:trixie-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      chromium xvfb python3 ca-certificates openssl util-linux \
      fonts-noto-core fonts-noto-cjk fonts-noto-color-emoji fonts-liberation2 \
      python3-openpyxl python3-pypdf \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 10001 box \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /home/box --shell /usr/sbin/nologin box \
 && mkdir -p /box /wire /run-wire /files /home/box \
 && chown 10001:10001 /wire /run-wire /files /home/box \
 && chmod 0700 /wire /run-wire /files /home/box

COPY box.py browser.py door.py gate.py gate_check.py look.py page.js pipe.py prove.py runner.py /box/

USER 10001:10001
WORKDIR /box
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LANG=C.UTF-8 TZ=Asia/Kuala_Lumpur
CMD ["python3", "/box/box.py"]
