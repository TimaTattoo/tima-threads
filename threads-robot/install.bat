@echo off
chcp 65001 >nul
cd /d "%~dp0"
call _python.bat
echo === Встановлення Threads Robot ===
echo Використовую: %PY%
%PY% --version || goto nopy
%PY% -m pip install --upgrade pip
%PY% -m pip install --upgrade playwright tzdata pytest || goto pipfail
%PY% -m playwright install chromium || goto pipfail
%PY% -c "import playwright.sync_api; print('Playwright OK')" || goto pipfail
echo.
echo ГОТОВО. Далі запусти "Вхід Tima Tattoo.bat".
pause
exit /b 0
:nopy
echo Python не знайдено. Встанови Python 3.13 з python.org з галочкою "Add python.exe to PATH".
pause
exit /b 1
:pipfail
echo.
echo ПОМИЛКА встановлення. Найімовірніше, твоя версія Python занадто нова.
echo Встанови Python 3.13 з https://www.python.org/downloads/ (стару версію видаляти не треба)
echo і запусти install.bat ще раз. Зроби скриншот цього вікна для Claude.
pause
exit /b 1
