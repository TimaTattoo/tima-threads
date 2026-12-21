@echo off
chcp 65001 >nul
echo Встановлюю Git і GitHub CLI...
winget install --id Git.Git -e --source winget
winget install --id GitHub.cli -e --source winget
echo.
echo Готово. Закрий це вікно і запусти "2 Створити репозиторій.bat".
pause
