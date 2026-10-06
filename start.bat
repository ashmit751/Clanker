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

REM ── Open browser and start Clanker ────────────────────────
echo [3/3] Launching Clanker at http://localhost:7842
start "" http://localhost:7842
venv\Scripts\python.exe run.py

pause
