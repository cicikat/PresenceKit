@echo off
setlocal
cd /d "%~dp0..\.."
if not exist ".venv\Scripts\python.exe" (
  echo Please install Emerald Presence first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" integrations\minecraft\private.py
set "result=%errorlevel%"
pause
exit /b %result%
