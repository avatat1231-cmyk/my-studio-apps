"""공영주차 도우미(apps/parking_helper) GitHub + Render 클라우드 배포 전용 폴더 생성 스크립트.

사용 예시:
    uv run python scripts/export_parking_deploy.py
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from apps.parking_helper.icon import ensure_pwa_icons
from shared.runtime import ensure_utf8_console, project_root

GITIGNORE = """__pycache__/
*.pyc
.venv/
.env
apps/parking_helper/config.json
"""

RENDER_YAML = """services:
  - type: web
    name: parking-helper-pwa
    runtime: python
    plan: free
    buildCommand: ""
    startCommand: python -m apps.parking_helper --host 0.0.0.0 --port $PORT
    healthCheckPath: /api/health
    envVars:
      - key: PYTHON_VERSION
        value: "3.12.13"
      - key: DEFAULT_NAVI
        value: kakaonavi
      - key: SEOUL_API_KEY
        sync: false
      - key: PUBLIC_DATA_KEY
        sync: false
      - key: KAKAO_REST_KEY
        sync: false
"""

DEPLOY_README = """# 공영주차 도우미 (안드로이드 PWA · Render 클라우드 배포판)

내 주변 및 목적지 주변 공영주차장의 **요금 · 실시간 주차 가능 자리**를 확인하고,
**카카오내비 · 티맵 · 네이버지도 · 카카오맵**으로 바로 길안내를 연결하는 모바일 웹앱(PWA)입니다.

## Render.com 무료 HTTPS 배포 방법 (약 3분)
1. 이 폴더의 파일들을 GitHub 새 저장소(Private/Public 무관)에 업로드(Push)합니다.
2. https://render.com 에 GitHub 계정으로 로그인합니다.
3. 우측 상단 **New + → Blueprint** 클릭 → 방금 만든 GitHub 저장소 선택
4. 환경변수 입력란에 발급받은 무료 API 키 입력 후 **Apply** 클릭:
   - `SEOUL_API_KEY`: 서울열린데이터광장 인증키 (서울 실시간 잔여면수)
   - `PUBLIC_DATA_KEY`: 공공데이터포털 Decoding 키 (전국 공영주차장)
   - `KAKAO_REST_KEY`: 카카오 로컬 REST API 키 (선택 — 목적지 검색 정확도 향상)
5. 배포 완료 후 생성된 `https://...onrender.com` 주소를 안드로이드 크롬에서 열고
   **앱 설치(홈 화면에 추가)**를 누르면 일반 앱처럼 사용할 수 있습니다.
"""


def export_deploy_bundle(root: Path | None = None) -> Path:
    base = (root or project_root()).resolve()
    ensure_pwa_icons(base / "apps" / "parking_helper" / "static")

    deploy_dir = base / "deploy" / "parking_helper"
    if deploy_dir.exists():
        # .git 폴더가 이미 있으면 보존하고 나머지 파일만 갱신
        for child in list(deploy_dir.iterdir()):
            if child.name == ".git":
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    deploy_dir.mkdir(parents=True, exist_ok=True)

    # 필요한 최소 모듈만 복사 (config.json, __pycache__ 제외 — API 키 유출 방지)
    (deploy_dir / "apps").mkdir(parents=True, exist_ok=True)
    (deploy_dir / "apps" / "__init__.py").write_text('"""Apps package."""\n', encoding="utf-8")
    shutil.copytree(
        base / "apps" / "parking_helper",
        deploy_dir / "apps" / "parking_helper",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "config.json"),
    )
    shutil.copytree(
        base / "shared",
        deploy_dir / "shared",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )

    (deploy_dir / "render.yaml").write_text(RENDER_YAML, encoding="utf-8")
    (deploy_dir / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
    (deploy_dir / "README.md").write_text(DEPLOY_README, encoding="utf-8")
    return deploy_dir


def main() -> int:
    ensure_utf8_console()
    out = export_deploy_bundle()
    print(f"클라우드 배포용 폴더 생성 완료: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
