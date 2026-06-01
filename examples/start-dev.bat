@echo off
setlocal enabledelayedexpansion

echo.
echo ================================
echo  MirrorX - Development Start
echo ================================
echo.

cd /d "%~dp0"
set "PROJECT_DIR=%~dp0.."

:: Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found. Install Python 3.11+ and add to PATH.
    pause
    exit /b 1
)
for /f "tokens=2" %%i in ('python --version 2^>^&1') do set PY=%%i
echo [OK] Python %PY%

:: Check Node.js
node --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Node.js not found. Install Node.js 18+ and add to PATH.
    pause
    exit /b 1
)
for /f %%i in ('node --version 2^>^&1') do set NV=%%i
echo [OK] Node.js %NV%
echo.

:: Setup backend
echo -- Backend setup --
cd /d "%PROJECT_DIR%\backend"
if not exist "venv" (
    echo [INFO] Creating virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)
call "venv\Scripts\activate.bat"
echo [INFO] Installing Python dependencies...
pip install -q -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install Python dependencies.
    pause
    exit /b 1
)
echo [OK] Backend ready.
echo.

:: Setup frontend
echo -- Frontend setup --
cd /d "%PROJECT_DIR%\frontend"
if not exist "node_modules" (
    echo [INFO] Installing Node.js dependencies...
    call npm install --silent
    if errorlevel 1 (
        echo [ERROR] Failed to install Node.js dependencies.
        pause
        exit /b 1
    )
)
echo [OK] Frontend ready.
echo.

echo ================================
echo  Starting MirrorX Services
echo ================================
echo.
echo  Backend:  http://localhost:8000
echo  Frontend: http://localhost:3000
echo  API Docs: http://localhost:8000/docs
echo.

set "BACKEND_DIR=%PROJECT_DIR%\backend"
set "FRONTEND_DIR=%PROJECT_DIR%\frontend"

:: Create PID directory
set "PID_DIR=%PROJECT_DIR%\.pids"
if not exist "%PID_DIR%" mkdir "%PID_DIR%"

:: Start backend in new window
start "MirrorX-Backend" cmd /k "cd /d %BACKEND_DIR% && call venv\Scripts\activate.bat && set LOG_LEVEL=INFO && uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"
echo [OK] Backend started

:: Wait for backend to be ready
timeout /t 3 /nobreak >nul

:: Start frontend in new window
start "MirrorX-Frontend" cmd /k "cd /d %FRONTEND_DIR% && npm run dev"
echo [OK] Frontend started

:: Wait and open browser
timeout /t 5 /nobreak >nul
start "" "http://localhost:3000"

echo.
echo [OK] Services running. Run stop-dev.bat to stop.
echo [OK] Check the two terminal windows for logs.
echo.
pause