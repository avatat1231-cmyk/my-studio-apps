@echo off
cd /d "%~dp0.."

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m apps.pdf_editor %*
) else (
    uv run python -m apps.pdf_editor %*
)
