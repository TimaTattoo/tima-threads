@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=%PATH%;C:\Program Files\Git\cmd;C:\Program Files\GitHub CLI"
where git >nul 2>nul || (echo Git не знайдено. Спершу запусти "1 Встановити Git.bat". & pause & exit /b 1)
where gh  >nul 2>nul || (echo GitHub CLI не знайдено. Спершу запусти "1 Встановити Git.bat". & pause & exit /b 1)

git config --global core.quotepath false
git config --global init.defaultBranch main
for /f "delims=" %%a in ('git config --global user.name') do set GN=%%a
if not defined GN (
  set /p GN=Твоє ім'я для комітів, наприклад Tima: 
  call git config --global user.name "%%GN%%"
)
for /f "delims=" %%a in ('git config --global user.email') do set GE=%%a
if not defined GE (
  set /p GE=Email від GitHub: 
  call git config --global user.email "%%GE%%"
)

gh auth status >nul 2>nul || (
  echo.
  echo Зараз відкриється браузер: увійди в GitHub і введи код, який покаже це вікно.
  gh auth login --hostname github.com --git-protocol https --web
)
gh auth status >nul 2>nul || (echo Вхід у GitHub не вдався. & pause & exit /b 1)
gh auth setup-git

if not exist ".git" git init
git add -A
git commit -m "Перший запис: робот Threads і бази тредів"
set "REPO=tima-threads"
set /p REPO=Назва репозиторію [tima-threads]: 
git remote get-url origin >nul 2>nul && (git push -u origin main) || (gh repo create "%REPO%" --private --source=. --remote=origin --push)
echo.
echo Готово! Репозиторій приватний. Відкрити в браузері:
gh repo view --web
pause
