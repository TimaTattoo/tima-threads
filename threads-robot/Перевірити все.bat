@echo off
chcp 65001 >nul
cd /d "%~dp0"
call _python.bat
echo === Перевірка робота: старі функції, нові функції, твої налаштування й бази тредів ===
%PY% -c "import pytest" 2>nul || %PY% -m pip install -q pytest
%PY% -m pytest -q -p no:cacheprovider tests
if errorlevel 1 (
  echo.
  echo [X] Є ПРОБЛЕМИ. Нічого не запускай, зроби скрін цього вікна і скинь Claude.
) else (
  echo.
  echo [OK] Усе працює. Далі можна "Тест без публікації.bat" для перевірки на живому Threads.
)
pause
