@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=src"
".venv\Scripts\python.exe" -X utf8 scripts\dmsa_switches.py --sync
if errorlevel 1 pause
