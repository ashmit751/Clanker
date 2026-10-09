@echo off
REM Clanker — Instant Cloudflare Remote Tunnel Launcher
REM Exposes Clanker securely to the internet with HTTPS via Cloudflare Quick Tunnels.
REM Zero account required, zero router port forwarding.

cd /d "%~dp0"
title CLANKER // SECURE REMOTE TUNNEL

echo ============================================================
echo   CLANKER — GLOBAL REMOTE ACCESS TUNNEL
echo ============================================================
echo.

REM ── Ensure bin directory exists ──────────────────────────────
if not exist "bin" mkdir "bin"

REM ── Check or download cloudflared ────────────────────────────
if not exist "bin\cloudflared.exe" (
    echo [1/2] Downloading Cloudflare Tunnel binary (one-time setup)...
    powershell -NoProfile -Command "Write-Host 'Downloading official cloudflared binary...'; Invoke-WebRequest -Uri 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile 'bin\cloudflared.exe' -UseBasicParsing"
    if not exist "bin\cloudflared.exe" (
        echo [ERROR] Failed to download cloudflared binary. Please check your internet connection.
        pause
        exit /b 1
    )
    echo Download complete.
) else (
    echo [1/2] Cloudflare Tunnel binary verified.
)

REM ── Check if Clanker server is online ────────────────────────
echo [2/2] Checking Clanker server status...
curl -s http://127.0.0.1:7842/ >nul 2>&1
if %errorlevel% neq 0 (
    echo Clanker server not detected on port 7842.
    echo Starting Clanker in a separate window...
    start "CLANKER CORE" "%~dp0start.bat"
    timeout /t 5 /nobreak >nul
)

echo.
echo ============================================================
echo   ESTABLISHING SECURE PUBLIC HTTPS TUNNEL...
echo   Look for the URL ending with '.trycloudflare.com' below!
echo   Open that URL on your phone or remote device to access Clanker.
echo ============================================================
echo.

bin\cloudflared.exe tunnel --url http://127.0.0.1:7842

pause
