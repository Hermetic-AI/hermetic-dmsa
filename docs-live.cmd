@echo off
setlocal
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -m mkdocs serve -a 127.0.0.1:50599
if errorlevel 1 pause
