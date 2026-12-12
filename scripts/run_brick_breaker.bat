@echo off
chcp 65001 > nul
cd /d "%~dp0.."
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8767 " ^| findstr "LISTENING"') do taskkill /F /PID %%a > nul 2>&1

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m apps.brick_breaker %*
) else (
    uv run python -m apps.brick_breaker %*
)
if errorlevel 1 pause
