@echo off
chcp 65001 >nul
cd /d "%~dp0"
schtasks /End /TN "Threads Alerts" >nul 2>nul
schtasks /Delete /TN "Threads Alerts" /F >nul 2>nul
schtasks /Query /TN "Threads Alerts" >nul 2>nul
if errorlevel 1 (echo Бот зупинено. Сам він не запуститься.) else (echo Не вдалося зупинити. Скинь скриншот Claude.)
pause
