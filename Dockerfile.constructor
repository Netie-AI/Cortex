# syntax=docker/dockerfile:1
# Public Constructor on /cortex. Auth stays on. This image does not set
# DMS_AUTH_DISABLED. Startup refuses that flag unless CORTEX_DEV_MODE is set.
# Hyperlift default path is Dockerfile (identical copy of this file).
# NAS runs this process as UID/GID 1200. Config is env-only.
ARG PYTHON_VERSION=3.11
ARG BASE_IMAGE=python:3.11.14-slim-bookworm@sha256:65a93d69fa75478d554f4ad27c85c1e69fa184956261b4301ebaf6dbb0a3543d
ARG APP_UID=1200
ARG APP_GID=1200

FROM ${BASE_IMAGE} AS build
ARG PYTHON_VERSION

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    CORTEX_PROFILE=core \
    PACK=dms \
    DMS_REFUSE_DEMO_KEYS=1 \
    PORT=8080

WORKDIR /app

COPY pyproject.toml README.md ./
COPY netie ./netie
COPY CortexOS ./CortexOS
COPY packs ./packs
COPY packages ./packages
COPY contract ./contract
COPY data/samples ./data/samples

# Supply chain (R13.1, HX-02): every third-party wheel is exact-pinned and
# hash-checked from requirements/image-constructor.lock.txt (scripts/lock_images.py,
# never hand-edited), then the project goes in with --no-deps. No build
# isolation, so the build backend is the hashed poetry-core from the lock.
COPY requirements/image-constructor.lock.txt ./requirements/
RUN pip install --no-cache-dir --only-binary :all: --require-hashes \
        -r requirements/image-constructor.lock.txt \
    && pip install --no-cache-dir --no-deps --no-build-isolation ".[dms]" \
    && python -c "from CortexOS.dms.warehouse_db import load_inventory_csv; load_inventory_csv()"

# Nothing writes bytecode at run time, so it is made here. Without it each restart compiles the engine again.
RUN python -m compileall -q /app/CortexOS /app/packages /app/packs

FROM ${BASE_IMAGE} AS runtime
ARG APP_UID=1200
ARG APP_GID=1200

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    HOME=/home/cortex \
    CORTEX_PROFILE=core \
    PACK=dms \
    DMS_REFUSE_DEMO_KEYS=1 \
    PORT=8080

WORKDIR /app

COPY --from=build /usr/local /usr/local
COPY --from=build /app /app

RUN mkdir -p /app/data/engine \
    && groupadd --gid ${APP_GID} cortex \
    && useradd --uid ${APP_UID} --gid ${APP_GID} --create-home --shell /usr/sbin/nologin cortex \
    && chown -R ${APP_UID}:${APP_GID} /app/data/engine /home/cortex

USER ${APP_UID}:${APP_GID}

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/cortex/login' % os.environ.get('PORT', '8080'), timeout=4)"

CMD ["sh", "-c", "python -m uvicorn CortexOS.api.main:app --host 0.0.0.0 --port ${PORT}"]
