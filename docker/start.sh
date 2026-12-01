#!/bin/bash
set -e
cd /app

# Schema management is handled by the app at startup (app/database.py
# init_db): it migrates managed databases, stamps + upgrades legacy
# databases without migration history, and creates fresh ones. An explicit
# `alembic upgrade head` here would break on legacy databases (the initial
# migration would clash with existing columns).

# Start uvicorn in background
uvicorn app.main:app --host 127.0.0.1 --port 8000 &
UVICORN_PID=$!

# Monitor: if uvicorn dies, kill nginx and exit
monitor() {
    while kill -0 $UVICORN_PID 2>/dev/null; do
        sleep 2
    done
    echo "[ERROR] uvicorn (PID $UVICORN_PID) exited unexpectedly"
    nginx -s stop 2>/dev/null
    exit 1
}
monitor &

# Graceful shutdown
cleanup() {
    echo "Shutting down..."
    kill $UVICORN_PID 2>/dev/null
    nginx -s stop 2>/dev/null
    wait $UVICORN_PID 2>/dev/null
    exit 0
}
trap cleanup SIGTERM SIGINT

# Start nginx in foreground
exec nginx -g "daemon off;"
