@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "..\threads-bots\common\stop.ps1" -Key tima
pause
