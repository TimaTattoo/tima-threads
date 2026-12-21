@echo off
chcp 65001 >nul
cd /d "%~dp0"
call _python.bat
if not exist logs mkdir logs
%PY% -m robot.main login "Urban Street Club" 2>&1
if errorlevel 1 (
  echo.
  echo Сталася помилка. Зроби скриншот цього вікна і скинь Claude.
)
pause
