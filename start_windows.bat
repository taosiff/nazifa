@echo off
title CampusSphere — Smart Campus Platform
echo ============================================================
echo   CampusSphere Setup & Launcher (Windows)
echo ============================================================
echo.

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Please install Python 3.11+ from https://www.python.org/downloads/
    echo (Check "Add Python to PATH" during installation.)
    pause
    exit /b 1
)

if not exist "venv\Scripts\python.exe" (
    echo [1/3] Creating virtual environment...
    python -m venv venv
    echo [2/3] Installing dependencies (this takes ~30 seconds)...
    venv\Scripts\python.exe -m pip install --upgrade pip >nul
    venv\Scripts\pip.exe install -r requirements.txt
) else (
    echo [OK] Virtual environment already exists.
)

echo [3/3] Starting CampusSphere at http://127.0.0.1:8000 ...
echo Press CTRL+C in this window to stop the server.
echo.
start "" http://127.0.0.1:8000
venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
pause
