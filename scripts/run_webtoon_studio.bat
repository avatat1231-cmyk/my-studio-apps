@echo off
cd /d "%~dp0.."

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m apps.webtoon_studio %*
) else (
    uv run python -m apps.webtoon_studio %*
)
