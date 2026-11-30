"""공통 런타임 및 경로 헬퍼."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def project_root() -> Path:
    """워크스페이스 루트 디렉터리 경로를 반환합니다."""
    return Path(__file__).resolve().parent.parent


def ensure_utf8_console() -> None:
    """Windows 터미널/pythonw 환경에서 stdout/stderr가 안전하게 동작하도록 설정합니다."""
    # pythonw.exe(콘솔 없음)로 실행 시 sys.stdout/stderr가 None이어서
    # tqdm·torch.hub·print 등에서 "'NoneType' object has no attribute 'write'" 오류가 나는 것을 방지
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass

