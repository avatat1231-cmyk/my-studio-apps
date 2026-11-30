@echo off
chcp 65001 > nul
cd /d "%~dp0.."

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" scripts\create_shortcut.py --desktop
) else (
    uv run python scripts\create_shortcut.py --desktop
)

echo.
pause

