#!/bin/sh
# Container entrypoint for Pokemon TCG Print Studio.
#
# Starts as root so it can prepare the mounted data/output folders on a NAS,
# then drops privileges to PUID:PGID (default 1000:1000) with gosu.
# Set RUN_AS_ROOT=true to skip the privilege drop.
set -eu

DATA_DIR="${POKEPRINT_DATA_DIR:-/app/data}"
OUTPUT_DIR="${POKEPRINT_OUTPUT_DIR:-/app/output}"
mkdir -p "$DATA_DIR" "$OUTPUT_DIR"

if [ "$(id -u)" = "0" ] && [ "${RUN_AS_ROOT:-false}" != "true" ]; then
    PUID="${PUID:-1000}"
    PGID="${PGID:-1000}"
    # Support arbitrary NAS UIDs/GIDs (Synology, QNAP, Unraid, TrueNAS, ...).
    groupmod -o -g "$PGID" app >/dev/null 2>&1 || true
    usermod -o -u "$PUID" app >/dev/null 2>&1 || true
    chown -R "$PUID:$PGID" "$DATA_DIR" "$OUTPUT_DIR" 2>/dev/null || true
    exec gosu "$PUID:$PGID" "$@"
fi

exec "$@"
