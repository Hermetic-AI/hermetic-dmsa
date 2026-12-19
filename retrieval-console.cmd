@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONPATH=src"
".venv\Scripts\python.exe" -m scripts.dmsa_switches --console
if errorlevel 1 pause
