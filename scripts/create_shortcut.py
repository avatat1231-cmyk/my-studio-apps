"""Windows 바로가기(.lnk) 아이콘 생성 스크립트.

어느 폴더(바탕화면, 시작 메뉴, 다른 드라이브 등)로 옮겨도 동작하도록
절대 경로와 작업 디렉터리, .ico 아이콘을 함께 지정한 바로가기를 만듭니다.

사용 예시:
    uv run python scripts/create_shortcut.py
    uv run python scripts/create_shortcut.py --desktop
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from apps.brick_breaker.icon import ensure_icon as ensure_brick_icon
from apps.fps_ranker_game.icon import ensure_icon as ensure_fps_icon
from apps.mp3_player.icon import ensure_icon
from apps.mr_extractor.icon import ensure_icon as ensure_mr_icon
from apps.oracle_web.icon import ensure_icon as ensure_oracle_icon
from apps.pdf_editor.icon import ensure_icon as ensure_pdf_icon
from apps.score_player.icon import ensure_icon as ensure_score_icon
from apps.voice_changer.icon import ensure_icon as ensure_voice_icon
from apps.webtoon_studio.icon import ensure_icon as ensure_webtoon_icon
from shared.runtime import ensure_utf8_console, project_root

# Windows에서 콘솔 창 깜빡임을 원천 차단하는 플래그
NO_WINDOW_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

SHORTCUT_NAME = "간단 MP3 플레이어.lnk"


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def resolve_desktop_dir() -> Path:
    """Windows 현재 사용자의 바탕화면 경로를 반환합니다."""
    proc = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; [Environment]::GetFolderPath('Desktop')",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    desktop = proc.stdout.strip()
    if not desktop:
        raise RuntimeError("바탕화면 경로를 확인할 수 없습니다.")
    return Path(desktop)


def create_mp3_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = SHORTCUT_NAME,
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 MP3 플레이어 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_icon(base / "apps" / "mp3_player" / "mp3_player.ico")
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.mp3_player'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '간단 MP3 플레이어 실행'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_oracle_web_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "초지능 AI 오라클.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 초지능 AI 오라클 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_oracle_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.oracle_web'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '초지능 AI 오라클 — 4대 운세 통합 웹앱'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_story_video_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "소설 오디오북 영상 변환기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 소설 오디오북 영상 변환기 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_icon(base / "apps" / "mp3_player" / "mp3_player.ico")
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.story_video'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '소설 오디오북 영상 변환기 실행'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_oracle_web_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "초지능 AI 오라클.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 초지능 AI 오라클 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_oracle_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.oracle_web'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '초지능 AI 오라클 — 4대 운세 통합 웹앱'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_pdf_editor_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "PDF Studio 편집기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 PDF Studio 편집기 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_pdf_icon(base / "apps" / "pdf_editor" / "pdf_editor.ico")
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.pdf_editor'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'PDF Studio 뷰어 및 편집기 실행'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_oracle_web_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "초지능 AI 오라클.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 초지능 AI 오라클 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_oracle_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.oracle_web'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '초지능 AI 오라클 — 4대 운세 통합 웹앱'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_score_player_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "Score Studio 악보 연주.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 Score Studio 악보 연주 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_score_icon(base / "apps" / "score_player" / "score_player.ico")
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.score_player'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'Score Studio 악보 인식 및 멀티 악기 연주'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_oracle_web_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "초지능 AI 오라클.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 초지능 AI 오라클 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_oracle_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.oracle_web'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '초지능 AI 오라클 — 4대 운세 통합 웹앱'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_voice_changer_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "Voice Studio 목소리 변환.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 Voice Studio 목소리 변환기 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_voice_icon(base / "apps" / "voice_changer" / "voice_changer.ico")
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.voice_changer'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'Voice Studio MP4 내 목소리 변환기'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_oracle_web_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "초지능 AI 오라클.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 초지능 AI 오라클 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_oracle_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.oracle_web'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '초지능 AI 오라클 — 4대 운세 통합 웹앱'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_webtoon_studio_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "Webtoon Studio 웹툰 제작.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 Webtoon Studio Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_webtoon_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.webtoon_studio'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'Webtoon Studio 소설/이미지 7단계 웹툰 제작 스튜디오'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_oracle_web_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "초지능 AI 오라클.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 초지능 AI 오라클 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_oracle_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.oracle_web'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '초지능 AI 오라클 — 4대 운세 통합 웹앱'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_mr_extractor_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "MR Studio 반주 추출기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 MR Studio (AI 반주 추출기) Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_mr_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.mr_extractor'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'MR Studio MP3/MP4 AI 반주(MR) 추출기'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_oracle_web_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "초지능 AI 오라클.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 초지능 AI 오라클 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_oracle_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.oracle_web'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '초지능 AI 오라클 — 4대 운세 통합 웹앱'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_fps_ranker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "FPS 랭커의 현실 데스매치.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 《FPS 랭커의 현실 데스매치》 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_fps_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.fps_ranker_game'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = 'FPS 랭커의 현실 데스매치 — 인터랙티브 전술 RPG'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def create_brick_breaker_shortcut(
    destination_dir: Path | None = None,
    *,
    shortcut_name: str = "벽돌깨기.lnk",
    root: Path | None = None,
) -> Path:
    """지정한 폴더에 벽돌깨기 웹앱 Windows 바로가기(.lnk)를 생성합니다."""
    base = (root or project_root()).resolve()
    target_dir = (destination_dir or base).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    target_exe = pythonw if pythonw.exists() else Path(sys.executable)
    icon_path = ensure_brick_icon()
    lnk_path = target_dir / shortcut_name

    ps_script = "\n".join(
        [
            "$shell = New-Object -ComObject WScript.Shell",
            f"$sc = $shell.CreateShortcut({_ps_quote(str(lnk_path))})",
            f"$sc.TargetPath = {_ps_quote(str(target_exe))}",
            "$sc.Arguments = '-m apps.brick_breaker'",
            f"$sc.WorkingDirectory = {_ps_quote(str(base))}",
            f"$sc.IconLocation = {_ps_quote(f'{icon_path},0')}",
            "$sc.Description = '레트로 아케이드 벽돌깨기 (Breakout)'",
            "$sc.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        creationflags=NO_WINDOW_FLAGS,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser(description="프로그램 바로가기(.lnk)를 생성합니다.")
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="Windows 바탕화면에 바로가기를 생성합니다.",
    )
    parser.add_argument(
        "--app",
        choices=["mp3", "story", "pdf", "score", "voice", "webtoon", "mr", "oracle", "fps", "brick", "all"],
        default="all",
        help="바로가기를 생성할 앱 (mp3, story, pdf, score, voice, webtoon, mr, oracle, fps, brick, all)",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=None,
        help="바로가기를 저장할 폴더 경로 (미지정 시 프로젝트 루트)",
    )
    args = parser.parse_args(argv)

    dest = resolve_desktop_dir() if args.desktop else args.dir
    if args.app in ("mp3", "all"):
        sc1 = create_mp3_shortcut(dest)
        print(f"바로가기 생성 완료: {sc1}")
    if args.app in ("story", "all"):
        sc2 = create_story_video_shortcut(dest)
        print(f"바로가기 생성 완료: {sc2}")
    if args.app in ("pdf", "all"):
        sc3 = create_pdf_editor_shortcut(dest)
        print(f"바로가기 생성 완료: {sc3}")
    if args.app in ("score", "all"):
        sc4 = create_score_player_shortcut(dest)
        print(f"바로가기 생성 완료: {sc4}")
    if args.app in ("voice", "all"):
        sc5 = create_voice_changer_shortcut(dest)
        print(f"바로가기 생성 완료: {sc5}")
    if args.app in ("webtoon", "all"):
        sc6 = create_webtoon_studio_shortcut(dest)
        print(f"바로가기 생성 완료: {sc6}")
    if args.app in ("mr", "all"):
        sc7 = create_mr_extractor_shortcut(dest)
        print(f"바로가기 생성 완료: {sc7}")
    if args.app in ("oracle", "all"):
        sc8 = create_oracle_web_shortcut(dest)
        print(f"바로가기 생성 완료: {sc8}")
    if args.app in ("fps", "all"):
        sc9 = create_fps_ranker_shortcut(dest)
        print(f"바로가기 생성 완료: {sc9}")
    if args.app in ("brick", "all"):
        sc10 = create_brick_breaker_shortcut(dest)
        print(f"바로가기 생성 완료: {sc10}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

