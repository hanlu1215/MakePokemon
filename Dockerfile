# syntax=docker/dockerfile:1
# Pokémon TCG Print Studio — NAS / LAN container image
# Works on linux/amd64 and linux/arm64 (built locally on the NAS with `docker compose build`).
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    POKEPRINT_HOST=0.0.0.0 \
    POKEPRINT_PORT=8000 \
    POKEPRINT_ALLOWED_HOSTS=* \
    ENABLE_ONLINE_PROVIDERS=true

WORKDIR /app

# gosu: drop from root to PUID:PGID after fixing volume ownership.
# tzdata: make TZ=Asia/Shanghai (or any zone) work for file names / logs.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates gosu tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 1000 app \
    && useradd --system --uid 1000 --gid app --home-dir /app --shell /usr/sbin/nologin app

# Install dependencies in a separate layer so code changes rebuild quickly.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY examples/deck_sample.txt examples/deck_sample_zh.txt ./examples/
COPY docker/entrypoint.sh /usr/local/bin/pokeprint-entrypoint
RUN sed -i 's/\r$//' /usr/local/bin/pokeprint-entrypoint \
    && chmod +x /usr/local/bin/pokeprint-entrypoint \
    && mkdir -p /app/data /app/output \
    && chown -R app:app /app

EXPOSE 8000
VOLUME ["/app/data", "/app/output"]

# Uses only the Python standard library so no curl/wget is needed in the image.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, sys, urllib.request; port=os.environ.get('POKEPRINT_PORT','8000'); sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=4).status == 200 else 1)"

# entrypoint.sh runs as root, chowns /app/data + /app/output to PUID:PGID and
# then execs this command as that user (gosu). Single worker on purpose: the
# app uses SQLite plus a short in-process provider cooldown cache.
ENTRYPOINT ["/usr/local/bin/pokeprint-entrypoint"]
CMD ["sh", "-c", "python -m app.init_db && exec uvicorn app.main:app --host ${POKEPRINT_HOST:-0.0.0.0} --port ${POKEPRINT_PORT:-8000} --no-access-log"]
