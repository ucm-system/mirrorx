#!/bin/bash
# MirrorX Development Startup Script (Linux/macOS/WSL)
# Usage: ./start-dev.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo ""
echo "================================"
echo " MirrorX - Development Start"
echo "================================"
echo ""

# ── Check dependencies ──────────────────────────────
if ! command -v python3 &>/dev/null; then
    echo "[ERROR] Python3 not found. Install Python 3.11+."
    exit 1
fi
PY_VER=$(python3 --version | awk '{print $2}')
echo "[OK] Python $PY_VER"

if ! command -v node &>/dev/null; then
    echo "[ERROR] Node.js not found. Install Node.js 18+."
    exit 1
fi
NV=$(node --version)
echo "[OK] Node.js $NV"
echo ""

# ── Backend setup with venv ───────────────────────────
echo "-- Backend setup --"
cd "$PROJECT_DIR/backend"

VENV_PATH="$PROJECT_DIR/backend/venv"

# Create venv if not exists or broken (shebang path mismatch)
NEED_CREATE=false
if [ ! -d "$VENV_PATH" ]; then
    NEED_CREATE=true
else
    # Test if pip is executable (venv might have wrong shebang paths)
    if ! "$VENV_PATH/bin/pip" --version >/dev/null 2>&1; then
        echo "[WARN] venv has incompatible paths, recreating..."
        rm -rf "$VENV_PATH"
        NEED_CREATE=true
    fi
fi

if [ "$NEED_CREATE" = true ]; then
    echo "[INFO] Creating virtual environment..."
    python3 -m venv "$VENV_PATH" --copies
    if [ ! -f "$VENV_PATH/bin/python" ]; then
        echo "[ERROR] Failed to create virtual environment."
        echo "  Try: sudo apt install python3-venv python3-full"
        exit 1
    fi
fi

# Install dependencies using venv's pip (with Tsinghua mirror for speed)
echo "[INFO] Installing Python dependencies..."
"$VENV_PATH/bin/pip" install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
"$VENV_PATH/bin/pip" install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if [ $? -ne 0 ]; then
    echo "[ERROR] Failed to install dependencies. Check requirements.txt"
    exit 1
fi
echo "[OK] Backend dependencies installed."
echo ""

# ── Frontend setup ──────────────────────────────────
echo "-- Frontend setup --"
cd "$PROJECT_DIR/frontend"

# Check if node_modules exists but has wrong platform binaries (WSL vs Windows)
if [ -d "node_modules" ]; then
    # Check for rollup binary - if it's Windows version, need to reinstall
    ROLLUP_LINUX="@rollup/rollup-linux-x64-gnu"
    if [ -d "node_modules/@rollup" ]; then
        if [ ! -d "node_modules/$ROLLUP_LINUX" ]; then
            echo "[WARN] node_modules has Windows binaries, reinstalling for Linux..."
            rm -rf node_modules package-lock.json
        fi
    fi
fi

if [ ! -d "node_modules" ]; then
    echo "[INFO] Installing Node.js dependencies..."
    npm install --silent
fi
echo "[OK] Frontend dependencies installed."
echo ""

echo "================================"
echo " Starting MirrorX Services"
echo "================================"
echo ""
echo "  Backend:  http://localhost:8000"
echo "  Frontend: http://localhost:3000"
echo "  API Docs: http://localhost:8000/docs"
echo ""

# ── Create PID tracking ─────────────────────────────
PID_DIR="$PROJECT_DIR/.pids"
mkdir -p "$PID_DIR"

# Start backend with venv's python
cd "$PROJECT_DIR/backend"
"$VENV_PATH/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload &
BACKEND_PID=$!
echo $BACKEND_PID > "$PID_DIR/backend.pid"
echo "[OK] Backend started (PID $BACKEND_PID)"

# Wait for backend to be ready
sleep 3
if curl -s http://localhost:8000/api/health > /dev/null 2>&1; then
    echo "[OK] Backend health check passed"
else
    echo "[WARN] Backend health check failed (may still be starting)"
fi

# Start frontend in background
cd "$PROJECT_DIR/frontend"
npm run dev &
FRONTEND_PID=$!
echo $FRONTEND_PID > "$PID_DIR/frontend.pid"
echo "[OK] Frontend started (PID $FRONTEND_PID)"

# Try to open browser
sleep 2
if command -v xdg-open &>/dev/null; then
    xdg-open "http://localhost:3000" &>/dev/null &
elif command -v open &>/dev/null; then
    open "http://localhost:3000" &>/dev/null &
fi

echo ""
echo "[OK] Services running. Run ./stop-dev.sh to stop."
echo ""

# ── Graceful shutdown handler ───────────────────────
cleanup() {
    echo ""
    echo "Shutting down services..."
    if [ -f "$PID_DIR/frontend.pid" ]; then
        kill $(cat "$PID_DIR/frontend.pid") 2>/dev/null
        echo "[OK] Frontend stopped"
    fi
    if [ -f "$PID_DIR/backend.pid" ]; then
        kill $(cat "$PID_DIR/backend.pid") 2>/dev/null
        echo "[OK] Backend stopped"
    fi
    rm -rf "$PID_DIR"
    echo "Done."
    exit 0
}
trap cleanup SIGTERM SIGINT

# Keep script running to maintain trap
wait