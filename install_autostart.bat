@echo off
REM Clanker — Autostart Installer
REM Creates a shortcut in Windows Startup folder so Clanker runs automatically on PC boot.

cd /d "%~dp0"
title CLANKER // AUTOSTART INSTALLER

echo ============================================================
echo   CLANKER — WINDOWS AUTOSTART INSTALLATION
echo ============================================================
echo.

set "TARGET_SCRIPT=%~dp0start_background.vbs"
set "STARTUP_FOLDER=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT_PATH=%STARTUP_FOLDER%\Clanker.lnk"

echo Target Script:   %TARGET_SCRIPT%
echo Startup Folder:  %STARTUP_FOLDER%
echo.

powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%SHORTCUT_PATH%'); $s.TargetPath = 'wscript.exe'; $s.Arguments = '\"%TARGET_SCRIPT%\"'; $s.WorkingDirectory = '%~dp0'; $s.Description = 'Clanker Local AI Assistant'; $s.Save()"

if exist "%SHORTCUT_PATH%" (
    echo [SUCCESS] Clanker has been added to your Windows Startup folder.
    echo Clanker will now launch seamlessly in the background on PC boot.
    echo Accessible anytime via http://localhost:7842 and over your local Wi-Fi.
) else (
    echo [ERROR] Failed to create startup shortcut.
)

echo.
pause
