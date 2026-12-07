@echo off
chcp 65001 > nul
cd /d "%~dp0.."
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8765 " ^| findstr "LISTENING"') do taskkill /F /PID %%a > nul 2>&1

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m apps.oracle_web %*
) else (
    uv run python -m apps.oracle_web %*
)
if errorlevel 1 pause
