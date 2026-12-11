"""Webtoon Studio(apps/webtoon_studio) Windows 단일 실행 파일(--onefile) 빌드 스크립트."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from apps.webtoon_studio.icon import ensure_icon
from shared.runtime import ensure_utf8_console, project_root

APP_NAME = "Webtoon_Studio"

EXCLUDED_MODULES = [
    "torch",
    "torchaudio",
    "torchvision",
    "scipy",
    "matplotlib",
    "pandas",
    "tkinter",
    "cv2",
    "transformers",
    "huggingface_hub",
    "diffusers",
    "accelerate",
    "gradio",
    "librosa",
    "soundfile",
    "datasets",
    "pytest",
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtMultimedia",
]


def build_webtoon_studio(*, onefile: bool = True) -> Path:
    root = project_root().resolve()
    dist_dir = root / "dist" / ("onefile" if onefile else "portable")
    work_dir = root / "build" / "pyinstaller_webtoon"
    dist_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    icon_path = ensure_icon(root / "apps" / "webtoon_studio" / "webtoon_studio.ico")
    entry_path = root / "apps" / "webtoon_studio" / "__main__.py"
    readme_path = root / "apps" / "webtoon_studio" / "README.md"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        APP_NAME,
        "--icon",
        str(icon_path),
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(work_dir),
        "--add-data",
        f"{icon_path};apps/webtoon_studio",
        "--paths",
        str(root),
    ]
    if readme_path.exists():
        cmd.extend(["--add-data", f"{readme_path};apps/webtoon_studio"])
    if onefile:
        cmd.append("--onefile")
    for mod in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(entry_path))

    subprocess.run(cmd, check=True)
    exe_path = dist_dir / (f"{APP_NAME}.exe" if onefile else f"{APP_NAME}/{APP_NAME}.exe")
    if not exe_path.exists():
        raise FileNotFoundError(f"빌드 결과물을 찾을 수 없습니다: {exe_path}")
    return exe_path


def main() -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser(description="Webtoon Studio 실행 파일 빌드")
    parser.add_argument("--onefile", action="store_true", default=True, help="단일 .exe 빌드")
    args = parser.parse_args()
    out = build_webtoon_studio(onefile=args.onefile)
    print(f"빌드 완료: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
