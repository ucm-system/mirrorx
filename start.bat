@echo off
REM MirrorX Development Startup Script for Windows
REM Handles both Windows native and WSL environments

echo.
echo ========================================
echo   MirrorX Development Environment
echo ========================================
echo.

REM Detect if running in WSL
set WSL_MODE=0
wsl.exe -e bash -c "echo 'WSL detected'" >nul 2>&1
if not errorlevel 1 (
    set WSL_MODE=1
    echo Detected: Running in WSL environment
    echo.
)

REM Check if Python is available
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH
    echo Please install Python 3.11+ from https://www.python.org/downloads/
    pause
    exit /b 1
)

REM Check if Node.js is available
node --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Node.js is not installed or not in PATH
    echo Please install Node.js 18+ from https://nodejs.org/
    pause
    exit /b 1
)

REM Check if skopeo is available (optional, warn if not found)
skopeo --version >nul 2>&1
if errorlevel 1 (
    echo WARNING: skopeo is not found in PATH
    echo Image sync will not work without skopeo
    echo On Windows, you need WSL2 or run in Docker
    echo.
)

REM Get the script directory
set SCRIPT_DIR=%~dp0
cd /d "%SCRIPT_DIR%"

if %WSL_MODE%==1 (
    echo.
    echo [WSL Mode] Starting services in WSL...
    echo.

    REM In WSL, use Linux commands directly
    wsl.exe -e bash -c "cd '%SCRIPT_DIR%' && cd backend && pip install -r requirements.txt && alembic upgrade head && python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 &"

    echo Backend starting in WSL on http://localhost:8000
    echo.

    wsl.exe -e bash -c "cd '%SCRIPT_DIR%' && cd frontend && npm install && npm run dev &"

    echo Frontend starting in WSL on http://localhost:3000
    echo.
) else (
    echo.
    echo [Windows Native Mode]
    echo.
    echo Choose how to run the backend:
    echo.
    echo 1. Use system Python (recommended, simpler)
    echo 2. Create/use virtual environment (if you need isolated deps)
    echo 3. Run backend in WSL (if you have WSL installed)
    echo.

    set /p choice="Choose option (1/2/3): "

    if "%choice%"=="1" (
        echo.
        echo [1/3] Using system Python for backend...
        cd backend
        echo Installing dependencies...
        pip install -q -r requirements.txt
        echo Running database migrations...
        alembic upgrade head
        echo.
        echo Starting backend server...
        start "MirrorX-Backend" cmd /k "python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000"
        echo Backend started on http://localhost:8000
    ) else if "%choice%"=="2" (
        echo.
        echo [1/3] Setting up virtual environment...
        cd backend
        if not exist "venv" (
            echo Creating virtual environment...
            python -m venv venv
        )
        echo Installing dependencies in venv...
        call venv\Scripts\activate.bat && pip install -q -r requirements.txt
        echo Running database migrations...
        call venv\Scripts\activate.bat && alembic upgrade head
        echo.
        echo Starting backend server...
        start "MirrorX-Backend" cmd /k "call venv\Scripts\activate.bat && python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000"
        echo Backend started on http://localhost:8000
    ) else if "%choice%"=="3" (
        echo.
        echo [1/3] Starting backend in WSL...
        wsl.exe -e bash -c "cd '%SCRIPT_DIR%' && cd backend && pip install -r requirements.txt && alembic upgrade head && python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 &"
        echo Backend started in WSL on http://localhost:8000
    ) else (
        echo Invalid choice, using system Python...
        cd backend
        pip install -q -r requirements.txt
        alembic upgrade head
        start "MirrorX-Backend" cmd /k "python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000"
    )

    echo.
    echo [2/3] Checking frontend dependencies...
    cd ..\frontend
    if not exist "node_modules" (
        echo Installing frontend dependencies...
        call npm install
    )

    echo.
    echo [3/3] Starting frontend server...
    start "MirrorX-Frontend" cmd /k "npm run dev"
    echo Frontend starting on http://localhost:3000
)

echo.
echo ========================================
echo   Services are starting up!
echo ========================================
echo.
echo Backend:  http://localhost:8000
echo Frontend: http://localhost:3000 (proxies /api to backend)
echo API Docs: http://localhost:8000/docs
echo Health:   http://localhost:8000/health
echo.
echo Two new windows have been opened:
echo   1. MirrorX-Backend (FastAPI server)
echo   2. MirrorX-Frontend (Vite dev server)
echo.
echo Close this window when ready.
echo The servers will keep running in their own windows.
echo Use stop.bat to stop all services.
echo.

pause