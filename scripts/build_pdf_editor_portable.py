"""PDF Studio(apps/pdf_editor) 포터블 Windows 배포판(.zip) 빌드 스크립트.

사용 예시:
    uv run python scripts/build_pdf_editor_portable.py
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from apps.pdf_editor.icon import ensure_icon
from shared.runtime import ensure_utf8_console, project_root

APP_NAME = "PDF_Studio"
ZIP_NAME = "PDF_Studio_Portable.zip"

EXCLUDED_MODULES = [
    # 프로젝트 내 다른 앱(TTS/영상)용 대형 패키지 제외
    "torch",
    "torchaudio",
    "torchvision",
    "scipy",
    "matplotlib",
    "tkinter",
    "f5_tts",
    "edge_tts",
    "yt_dlp",
    "transformers",
    "huggingface_hub",
    "librosa",
    "soundfile",
    "datasets",
    "accelerate",
    "diffusers",
    "gradio",
    "einops",
    "numba",
    "llvmlite",
    "sympy",
    "pymupdf_layout",
    "pymupdf4llm",
    "pytest",
    # 사용하지 않는 PySide6 대형 모듈 제외
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick3D",
    "PySide6.QtQml",
    "PySide6.QtSql",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtTest",
    "PySide6.QtNetwork",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtWebSockets",
    "PySide6.QtWebChannel",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtTextToSpeech",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtGraphs",
    "PySide6.QtHttpServer",
    "PySide6.QtSpatialAudio",
]

SHORTCUT_BAT = """@echo off
chcp 65001 > nul
set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\\" set "APP_DIR=%APP_DIR:~0,-1%"
set "EXE_PATH=%APP_DIR%\\PDF_Studio.exe"

if not exist "%EXE_PATH%" (
    echo [오류] PDF_Studio.exe를 찾을 수 없습니다: %EXE_PATH%
    pause
    exit /b 1
)

powershell -NoProfile -Command "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $desktop = [Environment]::GetFolderPath('Desktop'); $shell = New-Object -ComObject WScript.Shell; $sc = $shell.CreateShortcut((Join-Path $desktop 'PDF Studio 편집기.lnk')); $sc.TargetPath = '%EXE_PATH%'; $sc.WorkingDirectory = '%APP_DIR%'; $sc.IconLocation = '%EXE_PATH%,0'; $sc.Description = 'PDF Studio 뷰어 및 편집기'; $sc.Save(); Write-Host ('바탕화면 바로가기 생성 완료: ' + (Join-Path $desktop 'PDF Studio 편집기.lnk'))"

echo.
pause
"""

REGISTER_ASSOC_BAT = """@echo off
chcp 65001 > nul
set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\\" set "APP_DIR=%APP_DIR:~0,-1%"
set "PDF_STUDIO_EXE=%APP_DIR%\\PDF_Studio.exe"

if not exist "%PDF_STUDIO_EXE%" (
    echo [오류] PDF_Studio.exe를 찾을 수 없습니다: %PDF_STUDIO_EXE%
    pause
    exit /b 1
)

powershell -NoProfile -Command "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $exe = $env:PDF_STUDIO_EXE; $base = 'HKCU:\\Software\\Classes\\Applications\\PDF_Studio.exe'; New-Item -Path ($base + '\\shell\\open\\command') -Force | Out-Null; New-Item -Path ($base + '\\DefaultIcon') -Force | Out-Null; New-Item -Path ($base + '\\SupportedTypes') -Force | Out-Null; New-Item -Path 'HKCU:\\Software\\Classes\\.pdf\\OpenWithList\\PDF_Studio.exe' -Force | Out-Null; Set-ItemProperty -Path $base -Name 'FriendlyAppName' -Value 'PDF Studio 편집기'; Set-ItemProperty -Path ($base + '\\DefaultIcon') -Name '(default)' -Value ($exe + ',0'); Set-ItemProperty -Path ($base + '\\shell\\open\\command') -Name '(default)' -Value ('\"' + $exe + '\" \"%1\"'); Set-ItemProperty -Path ($base + '\\SupportedTypes') -Name '.pdf' -Value ''; Write-Host ('PDF 연결 프로그램 등록 완료: ' + $exe); Write-Host '이제 PDF 파일 우클릭 -> 연결 프로그램 목록에서 [PDF Studio 편집기]를 선택할 수 있습니다.'"

echo.
pause
"""

README_TXT = """============================================================
  PDF Studio (Windows 포터블 PDF 뷰어 & 편집기)
============================================================

[설치 및 실행 방법]
1. 이 압축파일(PDF_Studio_Portable.zip)을 원하는 폴더(예: C:\\PDF_Studio 또는 D:\\PDF_Studio)에 압축 해제합니다.
2. 폴더 안의 'PDF_Studio.exe'를 더블클릭하여 실행합니다.
   (Python이나 별도 프로그램 설치가 필요 없습니다.)
3. 바탕화면에 아이콘을 만들려면 '바탕화면_바로가기_만들기.bat'을 한 번 실행하세요.
4. PDF 파일 기본 연결 프로그램 목록에 등록하려면 'PDF_연결프로그램_등록.bat'을 한 번 실행하세요.
   (관리자 권한 없이 등록되며, 폴더 위치를 옮긴 뒤 다시 실행하면 경로가 자동 갱신됩니다.)

[처음 실행 시 Windows 보안 경고가 뜨는 경우]
- "Windows의 PC 보호" 창이 나타나면 [추가 정보] → [실행]을 클릭하세요.

[주의]
- PDF_Studio.exe만 따로 빼내면 실행되지 않습니다. 반드시 '_internal' 폴더와 함께 두어야 합니다.
- 폴더 위치를 옮긴 경우에는 '바탕화면_바로가기_만들기.bat'과 'PDF_연결프로그램_등록.bat'을 다시 실행해 주세요.

[주요 기능]
- 보기/검색/확대·축소 (Ctrl + 마우스 휠)
- 페이지 관리: 썸네일 드래그 순서 변경, 회전, 복제, 삭제, 빈 페이지 삽입, PDF 합치기/분할/추출
- 편집: 기존 텍스트 클릭 수정, 새 텍스트 추가, 이미지 삽입, 전자 서명(직접 그리기/이미지)
- 주석: 형광펜, 밑줄, 취소선, 메모, 도형(사각형/타원/직선/화살표), 펜, 주석 지우개
- 영역 캡처(스냅샷): 드래그 영역 고해상도 클립보드 복사 및 PNG 저장 (150/200/300 DPI)
- 변환 및 보안: PDF↔이미지, PDF→Word(.docx), 스캔본 OCR(텍스트 추출/검색 가능한 PDF), 워터마크, 암호화/해제
"""


def _write_helper_files_and_zip(app_out_dir: Path, zip_path: Path) -> Path:
    exe_path = app_out_dir / f"{APP_NAME}.exe"
    if not exe_path.exists():
        raise RuntimeError(f"빌드된 실행 파일을 찾을 수 없습니다: {exe_path}")

    # 사무실 PC용 바로가기 생성 / 연결 프로그램 등록 배치파일 및 사용설명서 추가
    (app_out_dir / "바탕화면_바로가기_만들기.bat").write_text(SHORTCUT_BAT, encoding="utf-8")
    (app_out_dir / "PDF_연결프로그램_등록.bat").write_text(REGISTER_ASSOC_BAT, encoding="utf-8")
    (app_out_dir / "사용방법.txt").write_text(README_TXT, encoding="utf-8")

    if zip_path.exists():
        zip_path.unlink()
    print(f"ZIP 압축 생성 중: {zip_path}")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(app_out_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path(APP_NAME) / file_path.relative_to(app_out_dir)
                zf.write(file_path, arcname.as_posix())

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"포터블 압축파일 생성 완료: {zip_path} ({size_mb:.1f} MB)")
    return zip_path


def _build_pyinstaller_cmd(
    base: Path,
    *,
    onefile: bool,
    dist_dir: Path,
    build_dir: Path,
    icon_path: Path,
    entry_script: Path,
) -> list[str]:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile" if onefile else "--onedir",
        "--windowed",
        "--name",
        APP_NAME,
        "--icon",
        str(icon_path),
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(build_dir),
        "--specpath",
        str(build_dir),
        "--paths",
        str(base),
        "--add-data",
        f"{icon_path};apps/pdf_editor",
        "--collect-data",
        "rapidocr_onnxruntime",
        "--collect-data",
        "docx",
        "--hidden-import",
        "fitz",
        "--hidden-import",
        "pymupdf",
        "--hidden-import",
        "pdf2docx",
        "--hidden-import",
        "rapidocr_onnxruntime",
        "--hidden-import",
        "PySide6.QtPrintSupport",
    ]
    for mod in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(entry_script))
    return cmd


def build_onefile(root: Path | None = None) -> Path:
    """단일 실행 파일(dist/onefile/PDF_Studio.exe)을 빌드합니다."""
    base = (root or project_root()).resolve()
    out_dir = base / "dist" / "onefile"
    build_dir = base / "build" / "pdf_editor_onefile"
    exe_path = out_dir / f"{APP_NAME}.exe"

    icon_path = ensure_icon(base / "apps" / "pdf_editor" / "pdf_editor.ico")
    entry_script = base / "apps" / "pdf_editor" / "__main__.py"

    if exe_path.exists():
        exe_path.unlink()
    if build_dir.exists():
        shutil.rmtree(build_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    cmd = _build_pyinstaller_cmd(
        base,
        onefile=True,
        dist_dir=out_dir,
        build_dir=build_dir,
        icon_path=icon_path,
        entry_script=entry_script,
    )
    print("PyInstaller 단일 실행 파일(--onefile) 빌드 시작...")
    subprocess.run(cmd, cwd=str(base), check=True)

    if build_dir.exists():
        shutil.rmtree(build_dir)
    if not exe_path.exists():
        raise RuntimeError(f"EXE 생성 실패: {exe_path}")
    size_mb = exe_path.stat().st_size / (1024 * 1024)
    print(f"단일 실행 파일 생성 완료: {exe_path} ({size_mb:.1f} MB)")
    return exe_path


def build_portable(root: Path | None = None, *, rezip_only: bool = False) -> Path:
    base = (root or project_root()).resolve()
    dist_dir = base / "dist"
    build_dir = base / "build" / "pdf_editor_portable"
    app_out_dir = dist_dir / APP_NAME
    zip_path = dist_dir / ZIP_NAME

    if rezip_only:
        return _write_helper_files_and_zip(app_out_dir, zip_path)

    icon_path = ensure_icon(base / "apps" / "pdf_editor" / "pdf_editor.ico")
    entry_script = base / "apps" / "pdf_editor" / "__main__.py"

    if app_out_dir.exists():
        shutil.rmtree(app_out_dir)
    if build_dir.exists():
        shutil.rmtree(build_dir)

    cmd = _build_pyinstaller_cmd(
        base,
        onefile=False,
        dist_dir=dist_dir,
        build_dir=build_dir,
        icon_path=icon_path,
        entry_script=entry_script,
    )

    print("PyInstaller 빌드 시작...")
    subprocess.run(cmd, cwd=str(base), check=True)

    # 임시 build 폴더 정리 (혼동 방지)
    if build_dir.exists():
        shutil.rmtree(build_dir)

    return _write_helper_files_and_zip(app_out_dir, zip_path)


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser(description="PDF Studio 포터블/단일 EXE 배포판을 빌드합니다.")
    parser.add_argument(
        "--rezip-only",
        action="store_true",
        help="기존 dist/PDF_Studio 폴더에 도우미 파일만 갱신하고 ZIP을 다시 생성합니다.",
    )
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="단일 실행 파일(dist/onefile/PDF_Studio.exe)로 빌드합니다.",
    )
    args = parser.parse_args(argv)
    if args.onefile:
        build_onefile()
    else:
        build_portable(rezip_only=args.rezip_only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
