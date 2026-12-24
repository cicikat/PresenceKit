@echo off
cd /d "%~dp0..\..\.."
".venv\Scripts\python.exe" integrations\minecraft\client\connect.py %*
pause
