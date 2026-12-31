@echo off
rem garigae management server install wizard (Windows). Runs server-install.ps1 next to this file.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0server-install.ps1" %*
echo.
pause
