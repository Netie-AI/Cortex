FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY night_shift ./night_shift
RUN pip install --no-cache-dir . \
    && groupadd --gid 1000 nightshift \
    && useradd --uid 1000 --gid 1000 --create-home --home-dir /home/nightshift --shell /usr/sbin/nologin nightshift \
    && mkdir -p /app/data \
    && chown -R 1000:1000 /app/data /home/nightshift
ENV PORT=8080 \
    HOME=/home/nightshift \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
EXPOSE 8080
USER 1000:1000
CMD ["uvicorn", "night_shift.server:api", "--host", "0.0.0.0", "--port", "8080"]
