"""MR Studio 다른 PC 배포용 설치 패키지(deploy/MR_Studio_Setup.zip) 빌드 스크립트."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_APP_DIR = PROJECT_ROOT / "apps" / "mr_extractor"
DEPLOY_DIR = PROJECT_ROOT / "deploy"
STAGE_DIR = DEPLOY_DIR / "MR_Studio_Installer"
ZIP_PATH = DEPLOY_DIR / "MR_Studio_Setup.zip"

APP_FILES = [
    "__init__.py",
    "__main__.py",
    "app.py",
    "gpu_demucs_worker.py",
    "icon.py",
    "loopback.py",
    "lyrics.py",
    "mixer.py",
    "separator.py",
    "README.md",
]

REQUIREMENTS_TXT = """PySide6>=6.7.0
Pillow>=10.0.0
numpy>=1.26.0
soundfile>=0.12.1
faster-whisper>=1.0.0
pyaudiowpatch>=0.2.12.6
einops>=0.7.0
julius>=0.2.7
openunmix>=1.2.1
dora-search>=0.1.12
lameenc>=1.7.0
pyyaml>=6.0
tqdm>=4.66.0
"""

INSTALL_BAT = r"""@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================
echo   MR Studio (AI 반주 추출 · 노래방 자막 · 보컬 녹음) 자동 설치
echo ============================================================
echo.

:: 1. Python 3.12 확인 (없으면 winget 자동 설치 시도)
set "PY_CMD="
where py >nul 2>&1
if %errorlevel%==0 (
    py -3.12 --version >nul 2>&1 && set "PY_CMD=py -3.12"
)
if not defined PY_CMD (
    where python >nul 2>&1
    if %errorlevel%==0 set "PY_CMD=python"
)
if not defined PY_CMD (
    echo [1/5] Python이 없어 winget으로 Python 3.12를 자동 설치합니다...
    winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
    echo.
    echo Python 설치가 완료되었습니다. 환경 변수 반영을 위해 이 창을 닫고
    echo [1_설치하기.bat]를 한 번 더 실행해 주세요.
    pause
    exit /b 0
)
echo [1/5] Python 확인 완료: %PY_CMD%

:: 2. FFmpeg 확인 (없으면 winget 자동 설치)
where ffmpeg >nul 2>&1
if not %errorlevel%==0 (
    echo [2/5] FFmpeg가 없어 winget으로 자동 설치합니다...
    winget install --id Gyan.FFmpeg -e --source winget --accept-package-agreements --accept-source-agreements
) else (
    echo [2/5] FFmpeg 확인 완료
)

:: 3. 가상환경(.venv) 생성
if not exist ".venv\Scripts\python.exe" (
    echo [3/5] 전용 가상환경(.venv)을 생성하는 중...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [오류] 가상환경 생성에 실패했습니다. Python 3.11~3.12가 설치되어 있는지 확인해 주세요.
        pause
        exit /b 1
    )
) else (
    echo [3/5] 기존 가상환경(.venv)을 재사용합니다.
)

".venv\Scripts\python.exe" -m pip install --upgrade pip

:: 4. NVIDIA GPU 유무 자동 판별 후 PyTorch(CUDA 또는 CPU) 설치
echo.
echo [4/5] 그래픽카드(GPU) 환경을 확인하는 중...
where nvidia-smi >nul 2>&1
if %errorlevel%==0 (
    echo  -> NVIDIA GPU가 감지되었습니다! 고속 CUDA PyTorch를 설치합니다...
    ".venv\Scripts\python.exe" -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu124
    if errorlevel 1 (
        echo  -> CUDA 12.4 설치 실패, CPU 버전으로 안전 전환합니다...
        ".venv\Scripts\python.exe" -m pip install torch torchaudio
    )
) else (
    echo  -> 일반 PC(CPU 모드)로 감지되었습니다! CPU용 PyTorch를 설치합니다...
    ".venv\Scripts\python.exe" -m pip install torch torchaudio
)

echo.
echo [5/5] MR Studio 필수 패키지 및 Demucs AI 엔진을 설치하는 중... (1~3분 소요)
".venv\Scripts\python.exe" -m pip install -r requirements_mr.txt
".venv\Scripts\python.exe" -m pip install --no-deps demucs

:: 아이콘 생성 및 바탕화면 바로가기 자동 생성
".venv\Scripts\python.exe" -c "from apps.mr_extractor.icon import ensure_icon; ensure_icon()"
powershell -NoProfile -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=New-Object -ComObject WScript.Shell; $sc=$s.CreateShortcut((Join-Path $d 'MR Studio 반주 추출기.lnk')); $sc.TargetPath=(Join-Path '%CD%' '.venv\Scripts\pythonw.exe'); $sc.Arguments='-m apps.mr_extractor'; $sc.WorkingDirectory='%CD%'; $sc.IconLocation=(Join-Path '%CD%' 'apps\mr_extractor\mr_studio.ico,0'); $sc.Description='MR Studio AI 반주 추출기'; $sc.Save()"

echo.
echo ============================================================
echo   설치가 모두 완료되었습니다!
echo   바탕화면의 [MR Studio 반주 추출기] 아이콘 또는
echo   [2_MR_Studio_실행.bat]를 더블클릭해 바로 실행하세요.
echo ============================================================
pause
"""

RUN_BAT = r"""@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
if not exist ".venv\Scripts\pythonw.exe" (
    echo 먼저 [1_설치하기.bat]를 실행해 설치를 완료해 주세요.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m apps.mr_extractor
"""


def build_installer() -> Path:
    DEPLOY_DIR.mkdir(parents=True, exist_ok=True)
    if STAGE_DIR.exists():
        shutil.rmtree(STAGE_DIR)
    target_app = STAGE_DIR / "apps" / "mr_extractor"
    target_app.mkdir(parents=True, exist_ok=True)
    (STAGE_DIR / "apps" / "__init__.py").write_text("", encoding="utf-8")

    # 아이콘이 없으면 먼저 생성
    from apps.mr_extractor.icon import ensure_icon

    ico = ensure_icon()
    shutil.copy2(ico, target_app / ico.name)

    for fname in APP_FILES:
        src = SRC_APP_DIR / fname
        if src.exists():
            shutil.copy2(src, target_app / fname)

    (STAGE_DIR / "requirements_mr.txt").write_text(REQUIREMENTS_TXT, encoding="utf-8")
    # Windows cmd.exe는 BOM이 있으면 첫 줄 @echo off를 오인하므로 반드시 BOM 없는 UTF-8 + CRLF로 저장
    (STAGE_DIR / "1_설치하기.bat").write_text(INSTALL_BAT.replace("\n", "\r\n"), encoding="utf-8", newline="")
    (STAGE_DIR / "2_MR_Studio_실행.bat").write_text(RUN_BAT.replace("\n", "\r\n"), encoding="utf-8", newline="")

    manual_md = (SRC_APP_DIR / "README.md").read_text(encoding="utf-8")
    (STAGE_DIR / "사용설명서_및_설치가이드.md").write_text(manual_md, encoding="utf-8")
    (STAGE_DIR / "사용설명서_및_설치가이드.txt").write_text(manual_md, encoding="utf-8-sig")

    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_p in sorted(STAGE_DIR.rglob("*")):
            if file_p.is_file():
                arcname = Path("MR_Studio") / file_p.relative_to(STAGE_DIR)
                zf.write(file_p, arcname.as_posix())
    return ZIP_PATH


if __name__ == "__main__":
    import sys

    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    out = build_installer()
    print(f"MR Studio 배포 패키지 생성 완료: {out} ({out.stat().st_size:,} bytes)")
