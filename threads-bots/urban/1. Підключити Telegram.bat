@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "..\..\threads-robot\_python.bat"
%PY% ..\common\connect.py urban
pause
