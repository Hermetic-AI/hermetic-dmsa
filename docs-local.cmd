@echo off
setlocal
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -m mkdocs build --strict --no-directory-urls -d site-local
if errorlevel 1 (
    pause
    exit /b 1
)
start "" "site-local\index.html"
