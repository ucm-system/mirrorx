@echo off
setlocal enabledelayedexpansion

echo.
echo ================================
echo  MirrorX - Stop Services
echo ================================
echo.

cd /d "%~dp0"
set "PROJECT_DIR=%~dp0.."

:: Kill backend process
echo [INFO] Stopping backend...
taskkill /FI "WINDOWTITLE eq MirrorX-Backend*" /F >nul 2>&1
if errorlevel 1 (
    echo [INFO] Backend window not found
) else (
    echo [OK] Backend stopped
)

:: Kill frontend process
echo [INFO] Stopping frontend...
taskkill /FI "WINDOWTITLE eq MirrorX-Frontend*" /F >nul 2>&1
if errorlevel 1 (
    echo [INFO] Frontend window not found
) else (
    echo [OK] Frontend stopped
)

:: Cleanup PID directory
set "PID_DIR=%PROJECT_DIR%\.pids"
if exist "%PID_DIR%" (
    rmdir /s /q "%PID_DIR%"
    echo [OK] PID directory cleaned
)

echo.
echo Done.
pause