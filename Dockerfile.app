# syntax=docker/dockerfile:1
# netie-app: the one Netie app for one company. Crew's company app at /app, port 8020,
# sign-in on. Runs as UID/GID 1200. Config is env-only and holds no key.
# Everything the company has is in one volume, /data: without a volume there it is gone with the container.
# How to run it: docs/INSTALL_ONE_APP.md.
ARG PYTHON_VERSION=3.11
ARG BASE_IMAGE=python:3.11.14-slim-bookworm@sha256:65a93d69fa75478d554f4ad27c85c1e69fa184956261b4301ebaf6dbb0a3543d
ARG APP_UID=1200
ARG APP_GID=1200

FROM ${BASE_IMAGE} AS build
ARG PYTHON_VERSION

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml README.md LICENSE NOTICE ./
COPY netie ./netie
COPY CortexOS ./CortexOS
COPY packs ./packs
COPY packages ./packages

# Supply chain (R13.1, HX-02): every third-party wheel is exact-pinned and
# hash-checked from requirements/image-app.lock.txt (scripts/lock_images.py,
# never hand-edited), then the project goes in with --no-deps. No build
# isolation, so the build backend is the hashed poetry-core from the lock.
COPY requirements/image-app.lock.txt ./requirements/
RUN pip install --no-cache-dir --only-binary :all: --require-hashes \
        -r requirements/image-app.lock.txt \
    && pip install --no-cache-dir --no-deps --no-build-isolation .

FROM ${BASE_IMAGE} AS runtime
ARG APP_UID=1200
ARG APP_GID=1200
# The full commit this image is built from. Care shows it as the running version.
ARG NETIE_REVISION=""

# LITELLM_LOCAL_MODEL_COST_MAP: litellm otherwise reads a price list from the internet at start.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    HOME=/home/netie \
    DMS_REFUSE_DEMO_KEYS=1 \
    LITELLM_LOCAL_MODEL_COST_MAP=True \
    CREW_AUDIENCE=customer \
    CREW_SIGNIN=1 \
    CREW_ROUTINES=1 \
    CREW_LIVE_PROBES=0 \
    CREW_DATA_DIR=/data/crew \
    CREW_PORT=8020 \
    NETIE_REVISION=${NETIE_REVISION}

WORKDIR /app

COPY --from=build /usr/local /usr/local
COPY --from=build /app /app

RUN mkdir -p /data /backup /between /figures \
    && groupadd --gid ${APP_GID} netie \
    && useradd --uid ${APP_UID} --gid ${APP_GID} --create-home --shell /usr/sbin/nologin netie \
    && chown -R ${APP_UID}:${APP_GID} /data /backup /home/netie /between /figures \
    && chmod 700 /data /backup /between /figures

USER ${APP_UID}:${APP_GID}

EXPOSE 8020
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['CREW_PORT']+'/healthz', timeout=4)"

# The port is CREW_PORT. Sign-in stands in front of everything, so listening beyond this container is safe.
CMD ["python", "-m", "CortexOS.crew", "--host", "0.0.0.0"]
