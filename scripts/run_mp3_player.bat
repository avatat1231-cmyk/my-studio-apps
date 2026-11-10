@echo off
cd /d "%~dp0.."

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m apps.mp3_player
) else (
    uv run python -m apps.mp3_player
)

