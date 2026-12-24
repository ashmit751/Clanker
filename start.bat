@echo off
REM Clanker — Advanced Deployment & Start Script for Windows
REM Starts Ollama with GPU & custom model directory, binds to 0.0.0.0, and launches Clanker.

cd /d "%~dp0"
title CLANKER // LOCAL AI SYSTEM

echo ============================================================
echo   CLANKER — ADVANCED LOCAL AI DESKTOP ASSISTANT
echo ============================================================
echo.

REM ── Conservative Ollama & GPU defaults (single model, 1 parallel request) ──
if not defined OLLAMA_MODELS if exist "E:\OllamaModels" set "OLLAMA_MODELS=E:\OllamaModels"
if not defined OLLAMA_NUM_PARALLEL set "OLLAMA_NUM_PARALLEL=1"
if not defined OLLAMA_MAX_LOADED_MODELS set "OLLAMA_MAX_LOADED_MODELS=1"

REM ── Check/Start Ollama ───────────────────────────────────────
echo [1/3] Verifying Ollama service...
curl -s http://127.0.0.1:11434/api/tags >nul 2>&1
if %errorlevel% neq 0 (
    echo Starting Ollama background engine (models: %OLLAMA_MODELS%)...
    taskkill /F /IM "ollama.exe" /T >nul 2>&1
    taskkill /F /IM "ollama app.exe" /T >nul 2>&1
    timeout /t 1 /nobreak >nul
    start "" /B ollama serve
    timeout /t 3 /nobreak >nul
) else (
    echo Ollama service already responding.
)

REM ── Wait for Ollama models to be ready ───────────────────────
set "MAX_RETRIES=20"
set "COUNT=0"
:wait_loop
set /a COUNT+=1
for /f "tokens=*" %%A in ('curl -s http://127.0.0.1:11434/api/tags ^| find "name"') do set "MODEL_FOUND=1"
if defined MODEL_FOUND (
    echo Ollama models online.
    goto :after_wait
)
if %COUNT% geq %MAX_RETRIES% (
    echo Notice: Proceeding with startup.
    goto :after_wait
)
timeout /t 1 /nobreak >nul
goto :wait_loop
:after_wait

REM ── Detect local IPv4 for LAN access ─────────────────────────
for /f "tokens=4" %%a in ('route print ^| findstr 0.0.0.0 ^| findstr /v "127.0.0.1" 2^>nul') do (
    if not defined LOCAL_IP set "LOCAL_IP=%%a"
)

echo.
echo [2/3] Deployment Endpoints Ready:
echo   - Local Desktop:   http://localhost:7842
if defined LOCAL_IP (
    echo   - Phone / Wi-Fi:   http://%LOCAL_IP%:7842
)
echo.

REM ── Check for tunnel argument ────────────────────────────────
if "%1"=="--tunnel" (
    echo [3/3] Launching with Cloudflare Tunnel...
    start "" "%~dp0tunnel.bat"
) else (
    echo [3/3] Launching Desktop Browser...
    start "" http://localhost:7842
)

REM ── Start FastAPI server ─────────────────────────────────────
venv\Scripts\python.exe run.py

pause
