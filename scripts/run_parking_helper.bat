@echo off
chcp 65001 > nul
cd /d "%~dp0.."

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m apps.parking_helper %*
) else (
    uv run python -m apps.parking_helper %*
)

echo.
pause
