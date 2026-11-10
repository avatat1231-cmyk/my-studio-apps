# 작업 공간 기본 규칙

이 작업 공간(`프로그램`)에서 새 프로그램이나 하위 프로젝트를 구성할 때는 아래 항목을 기본 세팅으로 적용합니다.

## Python 및 패키지 환경
- 실행 및 의존성 관리는 `uv`와 프로젝트 루트의 `.venv`(Python 3.12)를 사용합니다.
- 전역 `pip` 또는 `WindowsApps\python.exe` 대신 `uv run python ...` 또는 `.venv\Scripts\python.exe`를 사용합니다.

## 에디터 / IDE 기본 세팅 (`.vscode/settings.json`)
새 폴더나 프로젝트를 초기화할 때도 `.vscode/settings.json`에 다음 기본 세팅을 포함합니다.
- `"python.defaultInterpreterPath": "${workspaceFolder}/.venv/Scripts/python.exe"`
- `"python.terminal.activateEnvironment": true`
- `"files.encoding": "utf8"`
- `"terminal.integrated.env.windows": { "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1" }`
- `"python.testing.unittestEnabled": true` (`tests/test_*.py` 대상)

## 새 프로그램 생성 규칙
- 실행 가능한 앱은 `apps/` 아래에 두고, Windows 더블클릭 실행용 `.bat` 파일은 `scripts/`에, 테스트는 `tests/`에 둡니다.
- `uv run python scripts/new_app.py <이름>`으로 기본 구조를 생성할 수 있습니다.

