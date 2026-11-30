@echo off
cd /d "%~dp0.."

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m apps.voice_changer %*
) else (
    uv run python -m apps.voice_changer %*
)
