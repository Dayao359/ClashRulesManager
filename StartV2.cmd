@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "DJANGO_SETTINGS_MODULE=config.v2"
set "TEMP=%CD%\.tmp\v2"
if not exist "%TEMP%" mkdir "%TEMP%"
set "TMP=%TEMP%"
if not exist ".venv\Scripts\python.exe" (
  echo Please install the dependencies following README.md first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" backend\manage.py local --port 8876 --open
if errorlevel 1 pause
