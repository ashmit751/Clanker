@echo off
REM Clanker — Start Script for Windows
REM Starts Ollama (with correct model path) then launches the app.

cd /d "%~dp0"

echo ============================================
echo   CLANKER — LOCAL AI INTERFACE
echo ============================================
echo.

REM ── Set Ollama model path ──────────────────────────────────
set OLLAMA_MODELS=E:\OllamaModels

REM ── Kill any stale Ollama processes ───────────────────────
echo [1/3] Stopping any existing Ollama processes...
taskkill /F /IM "ollama.exe" /T >nul 2>&1
taskkill /F /IM "ollama app.exe" /T >nul 2>&1
timeout /t 2 /nobreak >nul

REM ── Start Ollama serve in background ──────────────────────
echo [2/3] Starting Ollama (models: %OLLAMA_MODELS%)...
start "" /B ollama serve
timeout /t 5 /nobreak >nul

REM Wait for Ollama to report models
set "MAX_RETRIES=30"
set "COUNT=0"
:wait_loop
    timeout /t 2 /nobreak >nul
    set /a COUNT+=1
    for /f "tokens=*" %%A in ('curl -s http://localhost:11434/api/tags ^| find "name"') do set "MODEL_FOUND=1"
    if defined MODEL_FOUND (
        echo Ollama models detected.
        goto :after_wait
    )
    if %COUNT% geq %MAX_RETRIES% (
        echo Timeout waiting for Ollama models. Proceeding anyway.
        goto :after_wait
    )
    if %COUNT% lss %MAX_RETRIES% (
        echo Waiting for Ollama to load models... (%COUNT%/%MAX_RETRIES%)
        goto :wait_loop
    )
:after_wait

REM ── Open browser and start Clanker ────────────────────────
echo [3/3] Launching Clanker at http://localhost:7842
start "" http://localhost:7842
venv\Scripts\python.exe run.py

pause
