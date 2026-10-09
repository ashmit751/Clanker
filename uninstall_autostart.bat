@echo off
REM Clanker — Autostart Uninstaller
REM Removes Clanker from Windows Startup folder.

cd /d "%~dp0"
title CLANKER // REMOVE AUTOSTART

set "STARTUP_FOLDER=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT_PATH=%STARTUP_FOLDER%\Clanker.lnk"

if exist "%SHORTCUT_PATH%" (
    del /f /q "%SHORTCUT_PATH%"
    echo [SUCCESS] Clanker removed from Windows Startup.
) else (
    echo [INFO] Clanker was not found in Windows Startup.
)

echo.
pause
