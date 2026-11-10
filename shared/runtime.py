"""공통 런타임 및 경로 헬퍼."""

from __future__ import annotations

import sys
from pathlib import Path


def project_root() -> Path:
    """워크스페이스 루트 디렉터리 경로를 반환합니다."""
    return Path(__file__).resolve().parent.parent


def ensure_utf8_console() -> None:
    """Windows 터미널에서 한글 출력이 깨지지 않도록 stdout/stderr를 UTF-8로 설정합니다."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass

