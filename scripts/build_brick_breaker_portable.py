"""레트로 벽돌깨기(apps/brick_breaker) Windows 단일 실행 파일(--onefile) 빌드 스크립트."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from apps.brick_breaker.icon import ensure_icon
from shared.runtime import ensure_utf8_console, project_root

APP_NAME = "Brick_Breaker"

EXCLUDED_MODULES = [
    "PySide6",
    "PyQt5",
    "PyQt6",
    "pymupdf",
    "fitz",
    "torch",
    "torchaudio",
    "torchvision",
    "scipy",
    "matplotlib",
    "numpy",
    "pandas",
    "tkinter",
    "cv2",
    "transformers",
    "diffusers",
    "gradio",
    "pytest",
]


def build_brick_breaker(*, onefile: bool = True) -> Path:
    root = project_root().resolve()
    dist_dir = root / "dist" / ("onefile" if onefile else "portable")
    work_dir = root / "build" / "pyinstaller_brick"
    dist_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    icon_path = ensure_icon(root / "apps" / "brick_breaker" / "brick_breaker.ico")
    entry_path = root / "apps" / "brick_breaker" / "__main__.py"
    static_src = root / "apps" / "brick_breaker" / "static"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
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
        f"{static_src};apps/brick_breaker/static",
        "--paths",
        str(root),
    ]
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
    parser = argparse.ArgumentParser(description="Brick Breaker 실행 파일 빌드")
    parser.add_argument("--onefile", action="store_true", default=True, help="단일 .exe 빌드")
    args = parser.parse_args()
    out = build_brick_breaker(onefile=args.onefile)
    print(f"빌드 완료: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
