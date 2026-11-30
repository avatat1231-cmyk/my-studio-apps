# 내 컴퓨터용 간단 프로그램 모음

이 컴퓨터(Windows)에서 직접 만들어 활용하는 작은 프로그램들을 관리하기 위한 기본 Python + `uv` 작업 공간입니다.

## 폴더 구조

```text
프로그램/
├── apps/                  # 실행 가능한 개별 프로그램들
│   ├── mp3_player/        # Windows용 간단 MP3 플레이어 (GUI)
│   ├── story_video/       # 소설/장문 텍스트 오디오북 영상 변환기 (GUI)
│   └── system_info.py     # 샘플 프로그램 (CLI / GUI 환경 정보 확인)
├── shared/                # 여러 프로그램이 함께 쓰는 공통 코드
│   └── runtime.py         # 경로 및 Windows UTF-8 콘솔 설정 헬퍼
├── scripts/               # 템플릿 생성기 및 더블클릭 실행용 .bat 런처 모음
├── tests/                 # 자동화 테스트 (unittest)
├── .python-version        # 사용할 Python 버전 (3.12)
├── pyproject.toml         # 프로젝트 설정 및 패키지 의존성 관리 (uv)
└── .gitignore             # Git 제외 목록
```

## 기본 환경 확인 및 실행

이 폴더는 `uv` 가상환경(`.venv`)을 사용합니다.

```powershell
# 소설 오디오북 영상 변환기 실행
uv run python -m apps.story_video

# MP3 플레이어 실행
uv run python -m apps.mp3_player

# 샘플 프로그램 터미널 실행
uv run python -m apps.system_info

# 샘플 프로그램 창(GUI) 실행
uv run python -m apps.system_info --gui

# 테스트 실행
uv run python -m unittest discover -s tests -v
```

`scripts\run_system_info.bat` 파일을 탐색기에서 더블클릭해서 바로 실행할 수도 있습니다.

## 새 프로그램 만들기

### 방법 1) 템플릿 자동 생성 도우미 사용 (권장)

```powershell
# CLI 프로그램 생성 (apps/, tests/, scripts/*.bat 자동 생성)
uv run python scripts/new_app.py file_cleaner

# 창(GUI) 프로그램 생성
uv run python scripts/new_app.py memo_pad --gui
```

### 방법 2) 직접 파일 만들기

1. `apps/` 폴더 안에 새 파일을 만듭니다 (예: `apps/file_organizer.py`).
2. 실행할 때는 다음 명령을 사용합니다.
   ```powershell
   uv run python -m apps.file_organizer
   ```
3. 외부 라이브러리가 필요할 때는 `pip` 대신 `uv add`로 추가합니다.
   ```powershell
   # 예: 엑셀 처리, 웹 요청, 자동화, exe 패키징 등
   uv add openpyxl requests
   uv add --dev ruff pytest
   ```
4. Windows 실행 파일(`.exe`)로 만들고 싶다면:
   ```powershell
   uv add --dev pyinstaller
   uv run pyinstaller --onefile apps/원하는프로그램.py
   ```

