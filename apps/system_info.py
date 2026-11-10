"""현재 컴퓨터의 기본 환경 정보를 확인하는 샘플 프로그램.

CLI 실행:
    uv run python -m apps.system_info

GUI 실행:
    uv run python -m apps.system_info --gui
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.runtime import ensure_utf8_console, project_root


def _format_gb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 ** 3):.1f} GB"


def collect_system_info(target_path: Path | None = None) -> dict[str, str]:
    """현재 시스템 및 작업 공간의 기본 정보를 수집합니다."""
    path = target_path or project_root()
    disk = shutil.disk_usage(path)
    return {
        "OS": f"{platform.system()} {platform.release()} ({platform.version()})",
        "아키텍처": platform.machine(),
        "호스트명": platform.node(),
        "CPU 논리 코어": str(os.cpu_count() or "알 수 없음"),
        "Python 버전": platform.python_version(),
        "Python 경로": sys.executable,
        "작업 폴더": str(path),
        "디스크 여유/전체": f"{_format_gb(disk.free)} / {_format_gb(disk.total)}",
    }


def format_system_info(info: dict[str, str]) -> str:
    """시스템 정보를 보기 쉬운 텍스트로 정렬합니다."""
    width = max((len(key) for key in info), default=0)
    lines = ["=== 현재 컴퓨터 환경 정보 ==="]
    for key, value in info.items():
        lines.append(f"{key:<{width}} : {value}")
    return "\n".join(lines)


def show_gui(info: dict[str, str]) -> None:
    """간단한 tkinter 창으로 시스템 정보를 표시합니다."""
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("컴퓨터 환경 정보")
    root.resizable(False, False)

    frame = ttk.Frame(root, padding=16)
    frame.grid(sticky="nsew")

    ttk.Label(frame, text="현재 컴퓨터 환경 정보", font=("Malgun Gothic", 12, "bold")).grid(
        row=0, column=0, columnspan=2, sticky="w", pady=(0, 10)
    )

    for idx, (key, value) in enumerate(info.items(), start=1):
        ttk.Label(frame, text=f"{key}:", font=("Malgun Gothic", 9, "bold")).grid(
            row=idx, column=0, sticky="nw", padx=(0, 10), pady=2
        )
        ttk.Label(frame, text=value, font=("Malgun Gothic", 9), wraplength=440).grid(
            row=idx, column=1, sticky="w", pady=2
        )

    ttk.Button(frame, text="닫기", command=root.destroy).grid(
        row=len(info) + 1, column=0, columnspan=2, pady=(12, 0)
    )
    root.mainloop()


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser(description="현재 컴퓨터 환경 정보를 출력합니다.")
    parser.add_argument("--gui", action="store_true", help="터미널 대신 창(GUI)으로 표시합니다.")
    args = parser.parse_args(argv)

    info = collect_system_info()
    if args.gui:
        show_gui(info)
    else:
        print(format_system_info(info))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

