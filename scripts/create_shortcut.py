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

from apps.mp3_player.icon import ensure_icon
from shared.runtime import ensure_utf8_console, project_root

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
            "[Environment]::GetFolderPath('Desktop')",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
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
        check=True,
    )
    if not lnk_path.exists():
        raise RuntimeError(f"바로가기 생성에 실패했습니다: {lnk_path}")
    return lnk_path


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser(description="MP3 플레이어 실행 바로가기(.lnk)를 생성합니다.")
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="Windows 바탕화면에 바로가기를 생성합니다.",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=None,
        help="바로가기를 저장할 폴더 경로 (미지정 시 프로젝트 루트)",
    )
    args = parser.parse_args(argv)

    dest = resolve_desktop_dir() if args.desktop else args.dir
    created = create_mp3_shortcut(dest)
    print(f"바로가기 생성 완료: {created}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
