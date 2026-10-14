@echo off
REM ============================================================
REM   CLANKER // ONE-CLICK INSTANT HOST LAUNCHER (< 10 SECONDS)
REM ============================================================
cd /d "%~dp0"
title CLANKER // ONE-CLICK HOST

if exist "venv\Scripts\python.exe" (
    venv\Scripts\python.exe host.py
) else (
    python host.py
)

if %errorlevel% neq 0 (
    echo.
    echo [ERROR] An error occurred while launching Clanker Host.
    pause
)
