@echo off
chcp 65001 >nul
cd /d "%~dp0"
schtasks /End /TN "Threads Alerts"
schtasks /Delete /TN "Threads Alerts" /F
pause
