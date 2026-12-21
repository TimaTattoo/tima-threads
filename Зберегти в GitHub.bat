@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=%PATH%;C:\Program Files\Git\cmd;C:\Program Files\GitHub CLI"
git status --short
set "MSG=Оновлення %date% %time:~0,5%"
set /p MSG=Що змінилось? (Enter = "%MSG%"): 
git add -A
git commit -m "%MSG%"
git push
pause
