@echo off
cd /d "%~dp0.."

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m apps.story_video
) else (
    uv run python -m apps.story_video
)
