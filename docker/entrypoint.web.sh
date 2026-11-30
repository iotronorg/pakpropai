#!/bin/sh
set -e

# A command given to the container (compose `command:`, `docker compose run web …`) runs instead of
# the server: the migrate services and one-off `manage.py` calls depend on it (KI-119).
if [ "$#" -gt 0 ]; then
    exec "$@"
fi

# WEB_SERVER (KI-132, owner decision 2026-11-30): `gunicorn` (default) serves HTTP with gthread workers
# (ADR-041: 2 workers x 8 threads, 120 s), so requests in flight and DB connections are bounded and an
# overload queues instead of failing. `daphne` (ASGI) serves the WebSockets under /ws/ in the `ws`
# container; the HTTPS proxy routes /ws/ there. Anything else is refused.
WEB_SERVER=${WEB_SERVER:-gunicorn}
case "$WEB_SERVER" in
    gunicorn|daphne) ;;
    *) echo "[web] WEB_SERVER must be gunicorn or daphne, not '$WEB_SERVER'" >&2; exit 64 ;;
esac

# Collect static files on every container start so the image doesn't need
# build-time secrets and static assets always match the current code revision.
# The WebSocket server serves no static files.
if [ "$WEB_SERVER" = "gunicorn" ]; then
    echo "[web] Collecting static files..."
    python manage.py collectstatic --noinput
fi

# Run migrations only when explicitly requested, e.g. from a one-off init
# container or a deploy hook.  Never run on every replica — the first replica
# or a dedicated migration job should own this.
if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
    echo "[web] Running database migrations..."
    python manage.py migrate --noinput
fi

# Prometheus multiprocess mode (ADR-050): gunicorn runs several worker processes, so their samples are
# written to one directory and added up on scrape. Start from an empty directory, or samples from
# processes of the previous container run are added to this one's.
if [ "$WEB_SERVER" = "gunicorn" ]; then
    PROMETHEUS_MULTIPROC_DIR=${PROMETHEUS_MULTIPROC_DIR:-/tmp/prometheus-web}
    export PROMETHEUS_MULTIPROC_DIR
fi
if [ -n "${PROMETHEUS_MULTIPROC_DIR:-}" ]; then
    rm -rf "${PROMETHEUS_MULTIPROC_DIR:?}"
    mkdir -p "$PROMETHEUS_MULTIPROC_DIR"
fi

if [ "$WEB_SERVER" = "daphne" ]; then
    # One process; each open socket's database work runs in Channels' thread pool. Run it with
    # DB_CONN_MAX_AGE=0 (compose does) so those threads do not keep connections open.
    echo "[web] Starting daphne (ASGI, WebSockets)..."
    exec daphne config.asgi:application \
        --bind 0.0.0.0 \
        --port "${PORT:-8000}" \
        --access-log -
fi

echo "[web] Starting gunicorn (gthread ${GUNICORN_WORKERS:-2}x${GUNICORN_THREADS:-8})..."
exec gunicorn config.wsgi:application \
    --worker-class gthread \
    --workers "${GUNICORN_WORKERS:-2}" \
    --threads "${GUNICORN_THREADS:-8}" \
    --timeout "${GUNICORN_TIMEOUT:-120}" \
    --graceful-timeout 30 \
    --keep-alive 5 \
    --bind "0.0.0.0:${PORT:-8000}" \
    --access-logfile -
