#!/bin/bash
# MirrorX Development Stop Script (Linux/macOS/WSL)
# Usage: ./stop-dev.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo ""
echo "================================"
echo " MirrorX - Stop Services"
echo "================================"
echo ""

PID_DIR="$PROJECT_DIR/.pids"

if [ ! -d "$PID_DIR" ]; then
    echo "[INFO] No PID directory found. Services may not be running."

    # Try to kill by process name as fallback
    echo "[INFO] Attempting to kill processes by name..."
    pkill -f "uvicorn app.main:app" 2>/dev/null && echo "[OK] Backend process killed" || echo "[INFO] No backend process found"
    pkill -f "vite" 2>/dev/null && echo "[OK] Frontend process killed" || echo "[INFO] No frontend process found"
    echo ""
    echo "Done."
    exit 0
fi

# Stop frontend
if [ -f "$PID_DIR/frontend.pid" ]; then
    FRONTEND_PID=$(cat "$PID_DIR/frontend.pid")
    if kill -0 $FRONTEND_PID 2>/dev/null; then
        kill $FRONTEND_PID 2>/dev/null
        echo "[OK] Frontend stopped (PID $FRONTEND_PID)"
    else
        echo "[INFO] Frontend process not running"
    fi
else
    echo "[INFO] No frontend PID found"
fi

# Stop backend
if [ -f "$PID_DIR/backend.pid" ]; then
    BACKEND_PID=$(cat "$PID_DIR/backend.pid")
    if kill -0 $BACKEND_PID 2>/dev/null; then
        kill $BACKEND_PID 2>/dev/null
        echo "[OK] Backend stopped (PID $BACKEND_PID)"
    else
        echo "[INFO] Backend process not running"
    fi
else
    echo "[INFO] No backend PID found"
fi

# Cleanup PID directory
rm -rf "$PID_DIR"

echo ""
echo "Done."