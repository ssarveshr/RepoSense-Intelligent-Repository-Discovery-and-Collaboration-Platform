
@echo off
setlocal

cd /d "%~dp0"

echo ==========================================
echo       RepoSense Development Launcher
echo ==========================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found.
    pause
    exit /b 1
)

where npm >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Node.js/npm not found.
    pause
    exit /b 1
)

if not exist "scripts\dev_tunnels.py" (
    echo [ERROR] scripts\dev_tunnels.py not found.
    pause
    exit /b 1
)

python scripts\dev_tunnels.py %*

echo.
echo RepoSense launcher stopped.
pause

endlocal
