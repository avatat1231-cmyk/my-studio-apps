"""새 프로그램 기본 파일(apps/, tests/, scripts/)을 생성하는 도우미 스크립트.

사용 예시:
    uv run python scripts/new_app.py file_cleaner
    uv run python scripts/new_app.py memo_pad --gui
"""

from __future__ import annotations

import argparse
import keyword
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.runtime import ensure_utf8_console, project_root

_CLI_TEMPLATE = '''"""{title} 프로그램."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.runtime import ensure_utf8_console


def run(name: str = "세상") -> str:
    """기본 동작을 수행합니다."""
    return f"안녕하세요, {{name}}! ({app_name})"


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser(description="{title}")
    parser.add_argument("--name", default="세상", help="출력할 대상 이름")
    args = parser.parse_args(argv)
    print(run(args.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

_GUI_TEMPLATE = '''"""{title} GUI 프로그램."""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.runtime import ensure_utf8_console


def build_message() -> str:
    """화면에 표시할 기본 문구를 반환합니다."""
    return "{title} 프로그램이 실행되었습니다."


def launch_gui() -> None:
    """기본 tkinter 창을 실행합니다."""
    root = tk.Tk()
    root.title("{title}")
    root.resizable(False, False)

    frame = ttk.Frame(root, padding=20)
    frame.grid(sticky="nsew")

    ttk.Label(frame, text=build_message(), font=("Malgun Gothic", 11)).grid(
        row=0, column=0, pady=(0, 12)
    )
    ttk.Button(frame, text="닫기", command=root.destroy).grid(row=1, column=0)
    root.mainloop()


def main() -> int:
    ensure_utf8_console()
    launch_gui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

_TEST_TEMPLATE = '''"""{app_name} 기본 테스트."""

from __future__ import annotations

import unittest

from apps.{app_name} import {test_target}


class {class_name}Tests(unittest.TestCase):
    def test_default_behavior(self) -> None:
        result = {test_target}()
        self.assertTrue(result)


if __name__ == "__main__":
    unittest.main()
'''

_BAT_TEMPLATE = """@echo off
chcp 65001 > nul
cd /d "%~dp0.."

if exist ".venv\\Scripts\\python.exe" (
    ".venv\\Scripts\\python.exe" -m apps.{app_name} %*
) else (
    uv run python -m apps.{app_name} %*
)

echo.
pause
"""


def validate_app_name(name: str) -> str:
    """모듈 이름으로 사용할 수 있는 유효한 이름인지 검증합니다."""
    if not name.isidentifier() or keyword.iskeyword(name) or not name.isascii():
        raise ValueError(
            f"'{name}'은(는) 사용할 수 없는 이름입니다. 영문 소문자, 숫자, 밑줄(_)만 사용하세요."
        )
    if name != name.lower():
        raise ValueError(f"'{name}'은(는) 영문 소문자와 밑줄(_)로 작성하세요.")
    return name


def _to_pascal_case(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_") if part)


def create_app_files(
    name: str,
    *,
    root: Path | None = None,
    gui: bool = False,
    with_bat: bool = True,
    force: bool = False,
) -> list[Path]:
    """새 프로그램 파일들을 생성하고 생성된 경로 목록을 반환합니다."""
    app_name = validate_app_name(name)
    base = root or project_root()
    title = app_name.replace("_", " ").title()

    targets: dict[Path, str] = {
        base / "apps" / f"{app_name}.py": (
            _GUI_TEMPLATE.format(title=title)
            if gui
            else _CLI_TEMPLATE.format(title=title, app_name=app_name)
        ),
        base / "tests" / f"test_{app_name}.py": _TEST_TEMPLATE.format(
            app_name=app_name,
            class_name=_to_pascal_case(app_name),
            test_target="build_message" if gui else "run",
        ),
    }
    if with_bat:
        targets[base / "scripts" / f"run_{app_name}.bat"] = _BAT_TEMPLATE.format(
            app_name=app_name
        )

    if not force:
        existing = [path for path in targets if path.exists()]
        if existing:
            joined = ", ".join(str(p) for p in existing)
            raise FileExistsError(f"이미 파일이 존재합니다: {joined}")

    created: list[Path] = []
    for path, content in targets.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        created.append(path)
    return created


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser(description="새 프로그램 기본 템플릿을 생성합니다.")
    parser.add_argument("name", help="생성할 프로그램 모듈 이름 (예: file_cleaner)")
    parser.add_argument("--gui", action="store_true", help="tkinter GUI 템플릿으로 생성합니다.")
    parser.add_argument("--no-bat", action="store_true", help="Windows .bat 런처는 만들지 않습니다.")
    parser.add_argument("--force", action="store_true", help="기존 파일이 있어도 덮어씁니다.")
    args = parser.parse_args(argv)

    try:
        created = create_app_files(
            args.name,
            gui=args.gui,
            with_bat=not args.no_bat,
            force=args.force,
        )
    except (ValueError, FileExistsError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1

    print("다음 파일을 생성했습니다:")
    for path in created:
        print(f" - {path}")
    print(f"실행 예시: uv run python -m apps.{args.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

