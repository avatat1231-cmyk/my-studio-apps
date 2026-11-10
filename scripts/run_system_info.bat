@echo off
chcp 65001 > nul
cd /d "%~dp0.."

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m apps.system_info %*
) else (
    uv run python -m apps.system_info %*
)

echo.
pause

