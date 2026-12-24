@echo off
cd /d "%~dp0..\..\.."
".venv\Scripts\python.exe" integrations\minecraft\client\connect.py --offline --local-port 25566 %*
if errorlevel 1 pause
